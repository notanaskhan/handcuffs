import Dispatch
import Foundation
import HCClient
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F179 (d), docs/sprints/F179.md § 5 rows 5 and 6, R9, R10: the reach check right before every act. Fakes
/// only; nothing is posted (LiveHandler holds no sink until F049, so "no post" is trivially true there and the
/// meaningful assertion is the `refused/unreachable` reply).
extension HCClientTests {
    static let forgedThumbnail = Rect(x: -177, y: 238, w: 95, h: 115)
    static let honestFrame = Rect(x: 100, y: 100, w: 800, h: 600)

    /// The act fixture, retargeted at the Scene's app (bundle `appID`, pid `appPID`).
    static func sceneAct(pid: Int? = Int(appPID)) throws -> AppTarget {
        let line = WireFixture.line("act--press").replacingOccurrences(of: "com.apple.Notes", with: appID)
            .replacingOccurrences(of: "\"pid\":4242", with: "\"pid\":\(pid.map(String.init) ?? "null")")
        guard case .act(let body) = try HCMessage.decode(line: Data(line.utf8)).body else {
            throw LiveRigError.noAct
        }
        return body.app
    }

    /// Puts the Scene's app in the Stage Manager strip with its AX frame forged equal to the thumbnail.
    static func forgeStrip(_ scene: Scene) {
        scene.workspace.stageManager = true
        scene.workspace.windowsByPID[appPID] = [
            FakeWindow(
                facts: WindowFacts(
                    ownerPID: appPID, onScreen: true, layer: 0, bounds: forgedThumbnail, alpha: 1.0))
        ]
        scene.workspace.statesOverride = [
            AXWindowState(bounds: forgedThumbnail, minimized: false, fullscreen: false)
        ]
    }

    final class Spans: @unchecked Sendable {
        private let lock = NSLock()
        private var items: [(String, Int64)] = []
        func add(_ code: String, _ us: Int64) { lock.withLock { items.append((code, us)) } }
        var codes: [String] { lock.withLock { items.map(\.0) } }
        var micros: [Int64] { lock.withLock { items.map(\.1) } }
    }

    static func preActService(
        _ scene: Scene, spans: Spans, language: (@Sendable (RunningApp) -> String?)? = nil
    )
        -> ObserveService
    {
        ObserveService(
            workspace: scene.workspace, counter: scene.counter, backend: scene.backend,
            clock: ContinuousClock(),
            send: { _ in }, terminate: { _ in }, language: language, preActSpan: { spans.add($0, $1) })
    }

    // MARK: PreActReach.decide

    @Test func decideNeedsAVerifiedPidAndAFreshOK() throws {
        let app = try Self.sceneAct()
        let verified = VerifiedApp(pid: appPID, bundleID: appID, launchDate: nil)
        func check(_ scene: Scene) -> (Int32?, String) throws(ReachError) -> ReachResult {
            { pid, bundle throws(ReachError) in
                try Reach.check(pid: pid, bundleID: bundle, workspace: scene.workspace, ax: scene.counter)
            }
        }
        let honest = Scene()
        #expect(PreActReach.decide(app: app, verified: verified, check: check(honest)) == .reachable)
        #expect(
            PreActReach.decide(app: app, verified: nil, check: check(honest)) == .unreachable("unverified"))
        let other = VerifiedApp(pid: appPID + 1, bundleID: appID, launchDate: nil)
        #expect(
            PreActReach.decide(app: app, verified: other, check: check(honest)) == .unreachable("unverified"))
        let otherBundle = VerifiedApp(pid: appPID, bundleID: "com.example.Other", launchDate: nil)
        #expect(
            PreActReach.decide(app: app, verified: otherBundle, check: check(honest))
                == .unreachable("unverified"))
        let strip = Scene()
        Self.forgeStrip(strip)
        #expect(
            PreActReach.decide(app: app, verified: verified, check: check(strip)) == .unreachable("off_stage")
        )
        let relaunched = Scene(apps: [
            RunningApp(
                pid: appPID, bundleID: appID, name: "Sample", launchDate: Date(timeIntervalSince1970: 5))
        ])
        #expect(
            PreActReach.decide(app: app, verified: verified, check: check(relaunched))
                == .unreachable("pid_reused"))
        let untrusted = Scene(counter: FakeAXCounter(error: .apiDisabled))
        #expect(
            PreActReach.decide(app: app, verified: verified, check: check(untrusted))
                == .unreachable("not_trusted"))
        let noPid = try JSONDecoder().decode(
            AppTarget.self, from: Data(#"{"bundleId":"\#(appID)","pid":null}"#.utf8))
        #expect(
            PreActReach.decide(app: noPid, verified: verified, check: check(honest)) == .unreachable("no_pid")
        )
    }

    // MARK: ObserveService.preAct (fresh, per act, on the observe queue)

    @Test func aForgedStripThumbnailIsUnreachableBeforeTheAct() throws {
        let scene = Scene()
        let spans = Spans()
        let service = Self.preActService(scene, spans: spans)
        #expect(observeNow(service, try observeBody())?.reach == .ok)  // verifies the pid
        Self.forgeStrip(scene)
        let app = try Self.sceneAct()
        #expect(service.queue.sync { service.preAct(app) } == .unreachable("off_stage"))
        #expect(spans.codes == ["off_stage"])
    }

    @Test func everyActChecksFreshWithNoCache() throws {
        let scene = Scene()
        let spans = Spans()
        let service = Self.preActService(scene, spans: spans)
        #expect(observeNow(service, try observeBody())?.reach == .ok)
        let (windows, displays, counts) = (
            scene.workspace.windowsCalls, scene.workspace.displaysCalls, scene.counter.calls.count
        )
        let app = try Self.sceneAct()
        #expect(service.queue.sync { service.preAct(app) } == .reachable)
        Self.forgeStrip(scene)
        #expect(service.queue.sync { service.preAct(app) } == .unreachable("off_stage"))
        #expect(scene.workspace.windowsCalls - windows == 2)
        #expect(scene.workspace.displaysCalls - displays == 2)
        #expect(scene.counter.calls.count - counts == 2)
        #expect(spans.codes == ["ok", "off_stage"] && spans.micros.allSatisfy { $0 >= 0 })
    }

    @Test func aRelaunchedProcessUnderTheSamePidIsUnreachable() throws {
        let scene = Scene()
        let spans = Spans()
        let service = Self.preActService(scene, spans: spans)
        #expect(observeNow(service, try observeBody())?.reach == .ok)
        scene.workspace.apps = [
            RunningApp(
                pid: appPID, bundleID: appID, name: "Sample", launchDate: Date(timeIntervalSince1970: 9))
        ]
        #expect(service.queue.sync { service.preAct(try! Self.sceneAct()) } == .unreachable("pid_reused"))
    }

    @Test func withNoObservationYetTheActIsUnreachable() throws {
        let scene = Scene()
        let service = Self.preActService(scene, spans: Spans())
        #expect(service.queue.sync { service.preAct(try! Self.sceneAct()) } == .unreachable("unverified"))
    }

    // MARK: LiveHandler (armed)

    @Test func anUnreachableArmedActIsRefusedUnreachable() throws {
        let rig = LiveRig()
        rig.reachable = false
        rig.onBridge { rig.handler.handle(rig.arm()) }
        let act = try rig.act(id: "act_unreachable0001")
        rig.onBridge { rig.handler.handle(act) }
        #expect(rig.replies.actResults.map(\.actionId) == ["act_unreachable0001"])
        #expect(rig.replies.actResults.map(\.status) == [.refused])
        #expect(rig.replies.actResults.map(\.reason) == [.unreachable])
        #expect(rig.reachChecks == 1)
        #expect(rig.sink.attempts == 0)
        for message in rig.replies.all { _ = try message.encodeCanonical() }
    }

    @Test func twoArmedActsAskTheCheckTwiceAndStopAndNotArmedComeFirst() throws {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(try! rig.act(id: "act_notarmed00001")) }
        #expect(rig.reachChecks == 0)  // not armed: refused before the reach check
        rig.onBridge { rig.handler.handle(rig.arm()) }
        rig.onBridge { rig.handler.handle(try! rig.act(id: "act_first0000001")) }
        rig.onBridge { rig.handler.handle(try! rig.act(id: "act_second000001")) }
        #expect(rig.reachChecks == 2)
        #expect(rig.replies.actResults.map(\.reason) == [.notArmed, .unsupported, .unsupported])
    }

    // MARK: the span line (R10: client-events.jsonl, codes and time only)

    @Test func thePreActLineCarriesNoAppFacts() {
        let line = ClientEventLog.preActLine(code: "off_stage", us: 1234, tsNs: 7)
        #expect(
            line == "{\"code\":\"off_stage\",\"event\":\"pre_act_reach\",\"ts_ns\":7,\"us\":1234,\"v\":1}\n")
        #expect(
            ClientEventLog.preActLine(code: "com.evil\"x", us: -1, tsNs: 7).contains("\"code\":\"other\""))
        #expect(ClientEventLog.preActLine(code: "ok", us: -5, tsNs: 1).contains("\"us\":0"))
    }

    // MARK: the app's language in the observation (F179 (b))

    @Test func aReachableObservationCarriesTheAppsLanguage() throws {
        let scene = Scene()
        let service = Self.preActService(scene, spans: Spans(), language: { _ in "de" })
        let body = try #require(observeNow(service, try observeBody()))
        #expect(body.reach == .ok && body.appLanguage == "de")
        let encoded = try HCMessage(
            id: "msg_0001observation", agent: "agt_cli", tsNs: 1, body: .observation(body)
        )
        .encodeCanonical()
        #expect(String(decoding: encoded, as: UTF8.self).contains("\"app_language\":\"de\""))
    }

    @Test func anUnreachableObservationHasNoLanguage() throws {
        let scene = Scene(onScreen: false)
        let service = Self.preActService(scene, spans: Spans(), language: { _ in "de" })
        let body = try #require(observeNow(service, try observeBody()))
        #expect(body.reach != .ok && body.appLanguage == nil)
        let encoded = try HCMessage(
            id: "msg_0001observation", agent: "agt_cli", tsNs: 1, body: .observation(body)
        )
        .encodeCanonical()
        #expect(String(decoding: encoded, as: UTF8.self).contains("\"app_language\":null"))
    }
}
