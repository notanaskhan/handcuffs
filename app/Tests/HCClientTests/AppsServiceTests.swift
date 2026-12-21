import Dispatch
import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCProtocol
import HCReach
import HCReachTestSupport
import Synchronization
import Testing

/// An `apps` request as the brain sends it, decoded from wire JSON (so it went through the schema).
func appsMessage(privateApp: String? = nil, agent: String = "agt_cli", id: String = "msg_0060apps")
    throws -> HCMessage
{
    let privateText = privateApp.map { "\"\($0)\"" } ?? "null"
    let json =
        "{\"agent\":\"\(agent)\",\"body\":{\"private_app\":\(privateText)},\"id\":\"\(id)\",\"ts_ns\":1,"
        + "\"type\":\"apps\",\"v\":1}"
    return try HCMessage.decode(line: Data(json.utf8))
}

/// F191 step 7 and Rev 1 R2/R14: the client's `apps` handler. Private mode refuses before any listing (the
/// latch is the observe handler's, reached by a `queue.sync` hop), a request naming an app latches it, the
/// listing runs on the apps queue (never the observe queue) and a latch set meanwhile drops the result.
@Suite struct AppsServiceTests {
    static let textEdit = "com.apple.TextEdit"

    struct Rig {
        let catalog = CatalogScene()
        let scene = Scene()
        let outbox = Outbox()
        let mirror: PrivacyMirror
        let observe: ObserveService
        let apps: AppsService
        let lines = LineLog()

        init(env: [String: String] = [:]) {
            mirror = PrivacyMirror(PrivateLatch(environment: env))
            let outbox = self.outbox
            observe = ObserveService(
                workspace: scene.workspace, counter: scene.counter, backend: scene.backend,
                clock: ContinuousClock(), send: { outbox.send($0) }, terminate: { outbox.terminate($0) },
                privateMode: PrivateLatch(environment: env), privacyMirror: mirror)
            catalog.bundle("/Applications/", "Safari.app", "com.apple.Safari")
            let lines = self.lines
            apps = AppsService(
                builder: catalog.builder(), latch: observe, send: { outbox.send($0) }, log: { lines.add($0) })
        }

        /// Sends `message` and waits for the one reply.
        func reply(_ message: HCMessage) throws -> (agent: String, body: AppsResultBody) {
            let before = outbox.messages.count
            apps.handle(message)
            for _ in 0..<500 where outbox.messages.count == before {
                _ = outbox.done.wait(timeout: .now() + 0.01)
            }
            let sent = try #require(outbox.messages.dropFirst(before).first)
            guard case .appsResult(let body) = sent.body else { throw ClientTestError.notObserve }
            return (sent.agent, body)
        }

        var listingCalls: Int { catalog.lister.calls + catalog.reader.reads + catalog.running.calls }
    }

    static let refused = AppsResultBody(
        replyTo: "msg_0060apps", status: .refused, reason: .privateMode, truncated: false, apps: [])

    @Test(arguments: [textEdit, "bad id!"])
    func privateLatchRefusesWithoutListing(_ envValue: String) throws {
        let rig = Rig(env: [PrivateLatch.environmentKey: envValue])
        #expect(try rig.reply(try appsMessage()).body == Self.refused)
        #expect(rig.listingCalls == 0)  // no lister, reader or running-app call
        #expect(rig.lines.all == ["handcuffs client: apps refused (private mode)"])
    }

    @Test func requestNamingPrivateAppLatchesThenRefuses() throws {
        let rig = Rig()
        #expect(try rig.reply(try appsMessage(privateApp: Self.textEdit)).body == Self.refused)
        #expect(rig.listingCalls == 0)
        #expect(rig.observe.latchState() == .app(Self.textEdit))
        // The latch is shared: an observe for another app is now refused.
        #expect(observeResult(rig.observe, try privateBody(bundle: appID, privateApp: nil)) == .refused)
    }

    @Test func listsWhenOff() throws {
        let rig = Rig()
        let (_, body) = try rig.reply(try appsMessage())
        #expect(
            body.status == .listed && body.reason == nil && body.apps.map(\.bundleId) == ["com.apple.Safari"])
        #expect(
            rig.lines.all.count == 1 && rig.lines.all[0].hasPrefix("handcuffs client: apps listed count=1 "))
        #expect(!rig.lines.all[0].contains("Safari"))  // counts and list_us only
    }

    @Test func replyEchoesAgentAndReplyTo() throws {
        let rig = Rig()
        let (agent, body) = try rig.reply(try appsMessage(agent: "agt_other", id: "msg_0099appsreq"))
        #expect(agent == "agt_other" && body.replyTo == "msg_0099appsreq")
        let (refusedAgent, refused) = try rig.reply(
            try appsMessage(privateApp: Self.textEdit, agent: "agt_x1", id: "msg_0100appsreq"))
        #expect(
            refusedAgent == "agt_x1" && refused.replyTo == "msg_0100appsreq" && refused.status == .refused)
    }

    @Test func repliesOnOwnQueue() throws {
        let rig = Rig()
        let gate = DispatchSemaphore(value: 0)
        let onAppsQueue = Mutex<Bool?>(nil)
        rig.catalog.lister.block = {
            onAppsQueue.withLock { $0 = DispatchQueue.getSpecific(key: AppsService.queueKey) != nil }
            gate.wait()
        }
        rig.apps.handle(try appsMessage())
        for _ in 0..<500 where onAppsQueue.withLock({ $0 }) == nil { usleep(1_000) }
        // The listing is blocked; an observe on the observe queue still completes (I8).
        #expect(observeNow(rig.observe, try privateBody(privateApp: nil)) != nil)
        #expect(onAppsQueue.withLock { $0 } == true)
        rig.catalog.lister.block = nil
        gate.signal()
        for _ in 0..<500 where !rig.outbox.messages.contains(where: { $0.type == .appsResult }) {
            usleep(1_000)
        }
        #expect(rig.outbox.messages.contains { $0.type == .appsResult })
    }

    @Test func latchSetDuringListingDropsResult() throws {
        let rig = Rig()
        let gate = DispatchSemaphore(value: 0)
        let entered = DispatchSemaphore(value: 0)
        rig.catalog.lister.block = {
            entered.signal()
            gate.wait()
        }
        rig.apps.handle(try appsMessage())
        #expect(entered.wait(timeout: .now() + 5) == .success)
        rig.catalog.lister.block = nil
        // Meanwhile an observe latches Private mode for TextEdit.
        _ = observeResult(rig.observe, try privateBody(bundle: Self.textEdit, privateApp: Self.textEdit))
        gate.signal()
        for _ in 0..<500 where !rig.outbox.messages.contains(where: { $0.type == .appsResult }) {
            usleep(1_000)
        }
        let sent = try #require(rig.outbox.messages.first { $0.type == .appsResult })
        #expect(sent.body == .appsResult(Self.refused))
    }

    @Test func bringForwardSeesAppsLatch() throws {
        let rig = Rig()
        #expect(try rig.reply(try appsMessage(privateApp: Self.textEdit)).body == Self.refused)
        #expect(rig.mirror.state == .app(Self.textEdit))
        let bring = BringRig(sharedMirror: rig.mirror)
        #expect(bring.reply(try bringMessage(bundle: bfNotes)) == refusedBody(.privateMode))
    }

    @Test func stoppedSendsNothing() throws {
        let catalog = CatalogScene()
        let scene = Scene()
        let outbox = Outbox()
        let observe = ObserveService(
            workspace: scene.workspace, counter: scene.counter, backend: scene.backend,
            clock: ContinuousClock(),
            send: { outbox.send($0) }, terminate: { outbox.terminate($0) })
        let apps = AppsService(
            builder: catalog.builder(), latch: observe, send: { outbox.send($0) }, isStopped: { true })
        apps.handle(try appsMessage())
        apps.queue.sync {}
        #expect(outbox.messages.isEmpty && catalog.lister.calls == 0)
    }
}

/// The client's fixed log lines, in order.
final class LineLog: @unchecked Sendable {
    private let lock = NSLock()
    private var lines: [String] = []
    func add(_ line: String) { lock.withLock { lines.append(line) } }
    var all: [String] { lock.withLock { lines } }
}
