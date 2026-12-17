import Foundation
import HCAccess
import HCAccessTestSupport
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

@testable import HCClient

/// F052 wiring (contract "Wiring", optional "Privacy latch copy"): until F036 arms Live and F049 wires the
/// ticket verifier, the real client answers every `bring_forward` with `refused not_armed` and runs nothing.
extension HCClientTests {
    @Test func theLiveWiringIsFailClosedUntilArmingLands() throws {
        let runner = FakeRunner()
        let outbox = BringOutbox()
        let service = BringForwardWiring.make(
            runner: runner, isStopped: { false }, privacy: PrivacyMirror(PrivateLatch()),
            own: OwnApps.current(), send: { outbox.send($0) })
        let message = try bringMessage()
        let reply = service.queue.sync { service.reply(to: message) }
        guard case .bringForwardDone(let body)? = reply?.body else {
            Issue.record("no reply")
            return
        }
        #expect(body.status == .refused && body.reason == .notArmed)
        #expect(runner.requests.isEmpty)
        #expect(BringForwardWiring.isArmed() == false)
        #expect(BringForwardWiring.verify(message) == .badTicket)
    }

    @Test func clientAppWiresTheHandlerAndTheAbort() throws {
        let code = LifecycleGuardrailTests.stripComments(
            try ClientPaths.read(ClientPaths.sources.appendingPathComponent("ClientApp.swift")))
        #expect(code.contains("BringForwardWiring.live("))
        #expect(code.contains("bringForward.handle(message)"))
        #expect(code.contains("bringForward.abort()"))
        #expect(code.contains("privacyMirror: privacyMirror"))
    }

    @Test func theObserveLatchIsMirroredForBringForward() throws {
        let scene = Scene()
        let mirror = PrivacyMirror(PrivateLatch())
        let outbox = Outbox()
        let service = ObserveService(
            workspace: scene.workspace, counter: scene.counter, backend: scene.backend,
            clock: ContinuousClock(),
            send: { outbox.send($0) }, terminate: { outbox.terminate($0) }, privacyMirror: mirror)
        #expect(mirror.state == .off)
        _ = observeResult(service, try privateBody(privateApp: appID))
        #expect(mirror.state == .app(appID))
        // Seeded from the env latch the brain sets at spawn.
        let seeded = PrivacyMirror(PrivateLatch(environment: [PrivateLatch.environmentKey: "bad id!"]))
        #expect(seeded.state == .invalid)
    }
}
