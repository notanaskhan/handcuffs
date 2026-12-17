import Dispatch
import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

let otherID = "com.example.Other"

/// Counts the service's Private mode refusals.
final class Refusals: @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0
    func add() { lock.withLock { count += 1 } }
    var total: Int { lock.withLock { count } }
}

/// An observe for `bundle` carrying `privateApp` (null when nil), decoded from wire JSON.
func privateMessage(bundle: String = appID, pid: Int? = nil, privateApp: String?) throws -> HCMessage {
    let pidText = pid.map(String.init) ?? "null"
    let privateText = privateApp.map { "\"\($0)\"" } ?? "null"
    let json =
        "{\"agent\":\"agt_cli\",\"body\":{\"app\":{\"bundle_id\":\"\(bundle)\",\"pid\":\(pidText)},"
        + "\"budget_ms\":250,\"find\":null,\"private_app\":\(privateText),\"step\":false},\"id\":\"msg_0001observe\","
        + "\"ts_ns\":1,\"type\":\"observe\",\"v\":1}"
    return try HCMessage.decode(line: Data(json.utf8))
}

func privateBody(bundle: String = appID, pid: Int? = nil, privateApp: String?) throws -> ObserveBody {
    guard case .observe(let body) = try privateMessage(bundle: bundle, pid: pid, privateApp: privateApp).body
    else { throw ClientTestError.notObserve }
    return body
}

extension Scene {
    func privateService(
        _ outbox: Outbox, _ refusals: Refusals, env: [String: String] = [PrivateLatch.environmentKey: appID]
    ) -> ObserveService {
        ObserveService(
            workspace: LoggingWorkspace(inner: workspace, log: log),
            counter: LoggingCounter(inner: counter, log: log),
            backend: LoggingBackend(inner: backend, log: log), clock: ContinuousClock(),
            send: { outbox.send($0) }, terminate: { outbox.terminate($0) },
            privateMode: PrivateLatch(environment: env), refused: { refusals.add() })
    }
}

/// F042: Private mode on the client. Fakes only: no AX, no window server, no TCC.
extension HCClientTests {
    static let invalidIDs = ["", "\(appID)\n", String(repeating: "a", count: 256), "com.example.Säm"]

    func expectNothingRead(_ scene: Scene, _ outbox: Outbox) {
        #expect(scene.log.entries.isEmpty)  // no workspace, AX counter or walk call
        #expect(scene.backend.calls.isEmpty)
        #expect(outbox.messages.isEmpty && outbox.exits.isEmpty)
    }

    @Test(arguments: [appID, nil, otherID] as [String?])
    func forgedObserveForAnotherAppIsRefused(_ privateApp: String?) throws {
        let scene = Scene(apps: [
            RunningApp(pid: appPID, bundleID: appID, name: "Sample"),
            RunningApp(pid: appPID + 1, bundleID: otherID, name: "Other"),
        ])
        let outbox = Outbox()
        let refusals = Refusals()
        let service = scene.privateService(outbox, refusals)
        #expect(observeResult(service, try privateBody(bundle: otherID, privateApp: privateApp)) == .refused)
        expectNothingRead(scene, outbox)
        service.handle(try privateMessage(bundle: otherID, privateApp: privateApp))
        service.queue.sync {}
        expectNothingRead(scene, outbox)
        #expect(refusals.total == 1)  // only `handle` reports; observe() just answers
    }

    @Test func thePrivateAppIsObservedAndWalked() throws {
        let scene = Scene()
        let body = try #require(
            observeNow(scene.privateService(Outbox(), Refusals()), try privateBody(privateApp: appID)))
        #expect(body.reach == .ok && !body.elements.isEmpty && body.app.pid == Int(appPID))
    }

    @Test func aNullPrivateAppWhileLatchedIsRefused() throws {
        let scene = Scene()
        let outbox = Outbox()
        let service = scene.privateService(outbox, Refusals())
        #expect(observeResult(service, try privateBody(privateApp: nil)) == .refused)
        expectNothingRead(scene, outbox)
    }

    @Test func exactMatchOnlyNoCasefolding() throws {
        let scene = Scene()
        let outbox = Outbox()
        let service = scene.privateService(outbox, Refusals())
        let upper = appID.uppercased()
        #expect(observeResult(service, try privateBody(bundle: upper, privateApp: upper)) == .refused)
        #expect(observeResult(service, try privateBody(bundle: upper, privateApp: appID)) == .refused)
        #expect(observeResult(service, try privateBody(privateApp: upper)) == .refused)
        expectNothingRead(scene, outbox)
        var latch = PrivateLatch(environment: [PrivateLatch.environmentKey: appID])
        let r1 = latch.admits(try privateBody(bundle: upper, privateApp: upper))
        #expect(!r1)
        #expect(!PrivateLatch.same("e\u{301}", "\u{e9}"))  // canonically equal, different bytes
    }

    @Test(arguments: invalidIDs)
    func anInvalidEnvironmentValueRefusesEverything(_ value: String) throws {
        let scene = Scene()
        let outbox = Outbox()
        let service = scene.privateService(outbox, Refusals(), env: [PrivateLatch.environmentKey: value])
        #expect(observeResult(service, try privateBody(privateApp: appID)) == .refused)
        #expect(observeResult(service, try privateBody(privateApp: nil)) == .refused)
        #expect(observeResult(service, try observeBody()) == .refused)
        expectNothingRead(scene, outbox)
        #expect(PrivateLatch(environment: [PrivateLatch.environmentKey: value]).state == .invalid)
    }

    @Test func withNoEnvironmentTheFirstPrivateRequestLatches() throws {
        let scene = Scene()
        let outbox = Outbox()
        let service = scene.privateService(outbox, Refusals(), env: [:])
        #expect(observeNow(service, try privateBody(privateApp: appID))?.reach == .ok)
        let walked = scene.log.entries.count
        #expect(observeResult(service, try privateBody(bundle: otherID, privateApp: nil)) == .refused)
        #expect(observeResult(service, try privateBody(privateApp: nil)) == .refused)
        #expect(scene.log.entries.count == walked)  // nothing more was read
    }

    @Test(arguments: invalidIDs)
    func anInvalidFirstPrivateAppLatchesInvalid(_ value: String) throws {
        var body = try privateBody(privateApp: appID)
        body.privateApp = value
        var latch = PrivateLatch()
        let r2 = latch.admits(body)
        #expect(!r2)
        #expect(latch.state == .invalid)
        let r3 = latch.admits(try privateBody(privateApp: appID))
        #expect(!r3)
        let r4 = latch.admits(try observeBody())
        #expect(!r4)
        let scene = Scene()
        let outbox = Outbox()
        let service = scene.privateService(outbox, Refusals(), env: [:])
        #expect(observeResult(service, body) == .refused)
        #expect(observeResult(service, try privateBody(privateApp: appID)) == .refused)
        #expect(observeResult(service, try observeBody()) == .refused)
        expectNothingRead(scene, outbox)
    }

    @Test func aRefusalDoesNotWedgeTheService() throws {
        let scene = Scene()
        let outbox = Outbox()
        let refusals = Refusals()
        let service = scene.privateService(outbox, refusals)
        service.handle(try privateMessage(bundle: otherID, privateApp: appID))
        service.handle(try privateMessage(privateApp: appID))
        #expect(outbox.done.wait(timeout: .now() + 10) == .success)
        service.queue.sync {}
        #expect(refusals.total == 1 && outbox.exits.isEmpty)
        let message = try #require(outbox.messages.first)
        guard case .observation(let body) = message.body else {
            Issue.record("expected an observation")
            return
        }
        #expect(outbox.messages.count == 1 && body.reach == .ok && !body.elements.isEmpty)
        #expect(body.app.bundleId == appID)
    }

    @Test func aDifferentPrivateAppNeverMovesTheLatch() throws {
        var latch = PrivateLatch(environment: [PrivateLatch.environmentKey: appID])
        let r5 = latch.admits(try privateBody(bundle: otherID, privateApp: otherID))
        #expect(!r5)
        let r6 = latch.admits(try privateBody(privateApp: otherID))
        #expect(!r6)
        #expect(latch.state == .app(appID))
        var learned = PrivateLatch()
        let r7 = learned.admits(try privateBody(privateApp: appID))
        #expect(r7)
        let r8 = learned.admits(try privateBody(bundle: otherID, privateApp: otherID))
        #expect(!r8)
        #expect(learned.state == .app(appID))
        let scene = Scene()
        let service = scene.privateService(Outbox(), Refusals(), env: [:])
        #expect(observeNow(service, try privateBody(privateApp: appID)) != nil)
        #expect(observeResult(service, try privateBody(bundle: otherID, privateApp: otherID)) == .refused)
        #expect(observeNow(service, try privateBody(privateApp: appID))?.reach == .ok)
    }

    @Test func offStaysOffWithoutAPrivateApp() throws {
        var latch = PrivateLatch(environment: ["HOME": "/Users/nobody"])
        #expect(latch.state == .off)
        let admitted = latch.admits(try observeBody())
        #expect(admitted && latch.state == .off)
    }

    // --- the target's pid can't be pinned → nothing walked -----------------------------------------------

    @Test func severalInstancesOfThePrivateAppAreNeverWalked() throws {
        let scene = Scene(apps: [
            RunningApp(pid: appPID, bundleID: appID, name: "Sample"),
            RunningApp(pid: appPID + 1, bundleID: appID, name: "Sample"),
        ])
        let body = try #require(
            observeNow(scene.privateService(Outbox(), Refusals()), try privateBody(privateApp: appID)))
        #expect(body.reach == .offSpace && body.app.pid == nil && body.elements.isEmpty)
        #expect(scene.backend.calls.isEmpty)
    }

    @Test func aPidOwnedByAnotherBundleIsNeverWalked() throws {
        let scene = Scene(apps: [
            RunningApp(pid: appPID, bundleID: appID, name: "Sample"),
            RunningApp(pid: 77, bundleID: otherID, name: "Other"),
        ])
        let body = try #require(
            observeNow(
                scene.privateService(Outbox(), Refusals()), try privateBody(pid: 77, privateApp: appID)))
        #expect(body.reach == .notRunning && body.app.pid == nil && body.elements.isEmpty)
        #expect(scene.backend.calls.isEmpty)
    }

    @Test func aPrivateAppThatIsNotRunningIsNeverWalked() throws {
        let scene = Scene(apps: [])
        let body = try #require(
            observeNow(scene.privateService(Outbox(), Refusals()), try privateBody(privateApp: appID)))
        #expect(body.reach == .notRunning && body.elements.isEmpty)
        #expect(scene.backend.calls.isEmpty)
    }
}
