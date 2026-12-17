import Dispatch
import Foundation
import HCAccess
import HCClient
import HCInput
import HCInputTestSupport
import HCProtocol
import HCStop
import HCStopTestSupport
import Testing

/// F034: the acknowledger sends the wire `stop` after the held keys are released; a stopped observe sends
/// nothing. FakeTap, FakeEventSink and fake backends only.
@Suite(.serialized) struct StopAckTests {
    final class Sent: @unchecked Sendable {
        private let lock = NSLock()
        private var items: [HCMessage] = []
        func add(_ message: HCMessage) { lock.withLock { items.append(message) } }
        var values: [HCMessage] { lock.withLock { items } }
    }

    struct Rig {
        let tap = FakeTap()
        let clock = ManualClock()
        let order = Recorder()
        let sent = Sent()
        let done = DispatchSemaphore(value: 0)
        let ledger: HeldLedger
        let controller: StopController

        init(sendOK: Bool = true) {
            let (order, sent, done) = (order, sent, done)
            let latch = StopLatch()
            let sink = FakeEventSink(onPost: { event in order.add(event.down ? "down" : "up") })
            ledger = StopRelease.ledger(
                sink: sink, latch: latch, processStart: FakeProcessStarts.alwaysRunning)
            let acknowledge = StopRelease.acknowledger(
                send: { message in
                    sent.add(message)
                    order.add("send")
                    return sendOK
                },
                log: { order.add("log \($0)") }, clock: { 7 })
            let handler = StopRelease.handler(
                ledger: ledger, log: { order.add("log \($0)") },
                acknowledge: { reason in
                    acknowledge(reason)
                    done.signal()
                })
            controller = StopController(
                backend: tap, latch: latch, clock: clock.source, timer: ManualTimer(), onStop: handler,
                onTapLost: {})
        }

        func waitForAck() -> Bool { done.wait(timeout: .now() + 2) == .success }
    }

    @Test func doubleEscReleasesThenSendsAGestureStop() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.ledger.down(.key(3), pid: 4242, agent: "agt_cli")
        rig.tap.key()
        rig.clock.advance(0.5)
        rig.tap.key()
        #expect(rig.waitForAck())
        #expect(rig.order.values == ["down", "up", "send"])
        let message = try #require(rig.sent.values.first)
        #expect(rig.sent.values.count == 1)
        #expect(message.agent == "agt_session" && message.tsNs == 7)
        guard case .stop(let body) = message.body else {
            Issue.record("not a stop")
            return
        }
        #expect(body.source == .gesture)
        // A valid wire line: it decodes back through the schema to the same message.
        let line = try message.encodeCanonical()
        #expect(try HCMessage.decode(line: line) == message)
        #expect(String(decoding: line, as: UTF8.self).contains("\"type\":\"stop\""))
    }

    @Test func manualStopSendsAButtonStop() {
        let rig = Rig()
        rig.controller.triggerStop(reason: .manual)
        #expect(rig.waitForAck())
        guard case .stop(let body) = rig.sent.values.first?.body else {
            Issue.record("not a stop")
            return
        }
        #expect(body.source == .button)
        #expect(StopRelease.source(for: .doubleEsc) == .gesture)
    }

    @Test func aFailedSendLogsOneFixedLineAndNeverThrows() {
        let rig = Rig(sendOK: false)
        rig.controller.triggerStop(reason: .manual)
        #expect(rig.waitForAck())
        #expect(rig.order.values == ["send", "log " + StopRelease.notSentLine])
        #expect(StopRelease.notSentLine == "hc-client: stop: the brain could not be told; stopped locally")
    }
}

/// F034: ObserveService and the client's stop latch.
extension HCClientTests {
    @Test func aLatchSetBeforeTheObserveReadsAndSendsNothing() throws {
        let scene = Scene()
        let latch = StopLatch()
        _ = latch.trigger(reason: .manual)
        let outbox = Outbox()
        let notices = Recorder()
        let service = ObserveService(
            workspace: scene.workspace, counter: scene.counter, backend: scene.backend,
            clock: ContinuousClock(),
            send: { outbox.send($0) }, terminate: { outbox.terminate($0) }, isStopped: { latch.isStopped },
            stopped: { notices.add("stopped") })
        service.handle(try observeMessage())
        service.queue.sync {}
        #expect(outbox.messages.isEmpty && notices.values == ["stopped"])
        #expect(scene.backend.calls.isEmpty)
        #expect(observeResult(service, try observeBody()) == .stopped)
    }

    @Test func aLatchSetMidWalkStopsTheWalkAndSendsNothing() throws {
        let scene = Scene()
        let latch = StopLatch()
        let seen = Recorder()
        scene.backend.onCall = { _ in
            seen.add("call")
            if seen.values.count == 4 { _ = latch.trigger(reason: .doubleEsc) }
        }
        let outbox = Outbox()
        let service = ObserveService(
            workspace: scene.workspace, counter: scene.counter, backend: scene.backend,
            clock: ContinuousClock(),
            send: { outbox.send($0) }, terminate: { outbox.terminate($0) }, isStopped: { latch.isStopped })
        #expect(observeResult(service, try observeBody()) == .stopped)
        #expect(scene.backend.calls.count == 4 && seen.values.count == 4)  // nothing read after the flip
        service.handle(try observeMessage())
        service.queue.sync {}
        #expect(outbox.messages.isEmpty)
    }

    /// Security review LOW (d): a latch set by the walk's last read (after it, nothing more is read, so the
    /// walk itself isn't cancelled) still keeps the observation from being sent.
    @Test func aLatchSetAfterTheLastReadStillSendsNothing() throws {
        let probe = Scene()
        _ = observeNow(probe.service(Outbox()), try observeBody())
        let total = probe.backend.calls.count
        #expect(total > 0)
        let scene = Scene()
        let latch = StopLatch()
        let seen = Recorder()
        scene.backend.onCall = { _ in
            seen.add("call")
            if seen.values.count == total { _ = latch.trigger(reason: .doubleEsc) }
        }
        let outbox = Outbox()
        let notices = Recorder()
        let service = ObserveService(
            workspace: scene.workspace, counter: scene.counter, backend: scene.backend,
            clock: ContinuousClock(), send: { outbox.send($0) }, terminate: { outbox.terminate($0) },
            isStopped: { latch.isStopped }, stopped: { notices.add("stopped") })
        service.handle(try observeMessage())
        service.queue.sync {}
        #expect(seen.values.count == total)
        #expect(outbox.messages.isEmpty && notices.values == ["stopped"])
    }
}
