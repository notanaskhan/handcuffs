import Dispatch
import Foundation
import HCClient
import HCInput
import HCInputTestSupport
import HCStop
import HCStopTestSupport
import Testing

/// F032: StopController's onStop releases the held ledger, then acknowledges (contract "Ordering and
/// threading", Rev 2 items 1 and 4). FakeTap + FakeEventSink only; waits are bounded, never sleeps.
@Suite(.serialized) struct StopReleaseTests {
    /// One ordered log shared by the sink, `log` and `acknowledge`.
    final class Ordered: @unchecked Sendable {
        private let lock = NSLock()
        private var items: [String] = []

        func add(_ item: String) { lock.withLock { items.append(item) } }

        var values: [String] { lock.withLock { items } }
    }

    /// A controller over FakeTap whose onStop is `StopRelease.handler` over a fake-sink ledger.
    final class Rig: @unchecked Sendable {
        let tap = FakeTap()
        let clock = ManualClock()
        let order: Ordered
        let acked: DispatchSemaphore
        let latch: StopLatch
        let sink: FakeEventSink
        let ledger: HeldLedger
        let controller: StopController

        /// - Parameters:
        ///   - before: runs in onStop before the handler (a test may hold the release back here).
        ///   - onPost: runs on every sink post, after the shared log records it.
        ///   - onAck: runs inside `acknowledge`, before the semaphore is signalled.
        init(
            before: @escaping @Sendable () -> Void = {},
            onPost: @escaping @Sendable (InputEvent, StopLatch) -> Void = { _, _ in },
            onAck: @escaping @Sendable (HeldLedger) -> Void = { _ in }
        ) {
            let order = Ordered()
            let acked = DispatchSemaphore(value: 0)
            let latch = StopLatch()
            let sink = FakeEventSink(onPost: { event in
                order.add("\(event.down ? "down" : "up") \(describe(event.input))")
                onPost(event, latch)
            })
            let ledger = StopRelease.ledger(
                sink: sink, latch: latch, processStart: FakeProcessStarts.alwaysRunning)
            let handler = StopRelease.handler(
                ledger: ledger, log: { order.add("log \($0)") },
                acknowledge: { reason in
                    order.add("ack \(reason.rawValue)")
                    onAck(ledger)
                    acked.signal()
                })
            (self.order, self.acked, self.latch, self.sink, self.ledger) = (order, acked, latch, sink, ledger)
            controller = StopController(
                backend: tap, latch: latch, clock: clock.source, timer: ManualTimer(),
                onStop: { reason in
                    before()
                    handler(reason)
                }, onTapLost: {})
        }

        func doubleEsc() {
            tap.key()
            clock.advance(0.5)
            tap.key()
        }

        /// Waits (bounded) for one acknowledgement.
        func waitForAck() -> Bool { acked.wait(timeout: .now() + 2) == .success }

        /// A short wait that is expected to time out (no extra acknowledgement).
        func noFurtherAck() -> Bool { acked.wait(timeout: .now() + 0.05) == .timedOut }
    }

    @Test func doubleEscReleasesShiftThenCmdThenAcknowledges() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.ledger.down(.modifier(.command), pid: 4242, agent: "agt_cli")
        rig.ledger.down(.modifier(.shift), pid: 4242, agent: "agt_cli")
        rig.doubleEsc()
        #expect(rig.waitForAck())
        #expect(
            rig.sink.events.map(describe) == [
                "cmd down {cmd} 4242", "shift down {cmd,shift} 4242", "shift up {cmd} 4242", "cmd up {} 4242",
            ])
        #expect(rig.order.values.last == "ack double_esc")
        #expect(rig.ledger.held.isEmpty)
        #expect(rig.noFurtherAck())
    }

    @Test func manualStopTakesTheSamePath() {
        let rig = Rig()
        rig.ledger.down(.key(0), pid: 4242, agent: "agt_cli")
        rig.controller.triggerStop(reason: .manual)
        #expect(rig.waitForAck())
        #expect(rig.order.values == ["down key(0)", "up key(0)", "ack manual"])
    }

    @Test func emptyLedgerStopPostsNothingAndStillAcknowledges() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.doubleEsc()
        #expect(rig.waitForAck())
        #expect(rig.sink.attempts == 0)
        #expect(rig.order.values == ["ack double_esc"])
    }

    @Test func latchIsSetBeforeEveryUp() {
        let seen = Recorder()
        let rig = Rig(onPost: { event, latch in if !event.down { seen.add("\(latch.isStopped)") } })
        rig.ledger.down(.key(1), pid: 4242, agent: "agt_cli")
        rig.ledger.down(.key(2), pid: 4242, agent: "agt_cli")
        rig.controller.triggerStop(reason: .manual)
        #expect(rig.waitForAck())
        #expect(seen.values == ["true", "true"])
    }

    @Test func releaseRunsOffTheTapThread() throws {
        let entered = DispatchSemaphore(value: 0)
        let proceed = DispatchSemaphore(value: 0)
        let rig = Rig(onPost: { event, _ in
            guard !event.down else { return }
            entered.signal()
            _ = proceed.wait(timeout: .now() + 5)
        })
        try rig.controller.start()
        rig.ledger.down(.key(3), pid: 4242, agent: "agt_cli")
        rig.doubleEsc()  // FakeTap delivers on this thread: returning here means the tap was not blocked.
        #expect(rig.latch.isStopped)
        #expect(entered.wait(timeout: .now() + 2) == .success)
        #expect(rig.noFurtherAck())
        proceed.signal()
        #expect(rig.waitForAck())
        #expect(rig.order.values == ["down key(3)", "up key(3)", "ack double_esc"])
    }

    @Test func repeatedTriggersReleaseAndAcknowledgeOnce() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.ledger.down(.key(4), pid: 4242, agent: "agt_cli")
        rig.doubleEsc()
        rig.doubleEsc()
        rig.controller.triggerStop(reason: .manual)
        #expect(rig.waitForAck())
        #expect(rig.noFurtherAck())
        #expect(rig.order.values == ["down key(4)", "up key(4)", "ack double_esc"])
    }

    @Test func downAfterTheLatchButBeforeTheReleaseIsSealed() throws {
        let hold = DispatchSemaphore(value: 0)
        let rig = Rig(before: { _ = hold.wait(timeout: .now() + 5) })
        try rig.controller.start()
        #expect(rig.ledger.down(.modifier(.command), pid: 4242, agent: "agt_cli") == .posted)
        rig.doubleEsc()
        #expect(rig.latch.isStopped)
        #expect(rig.ledger.down(.key(45), pid: 4242, agent: "agt_cli") == .sealed)
        #expect(rig.ledger.held.map(\.input) == [.modifier(.command)])
        hold.signal()
        #expect(rig.waitForAck())
        #expect(rig.order.values == ["down cmd", "up cmd", "ack double_esc"])
    }

    @Test func failedReleaseLogsACountAndStillAcknowledges() {
        let rig = Rig()
        rig.ledger.down(.key(5), pid: 4242, agent: "agt_cli")
        rig.sink.fail(.init(.key(5), down: false), times: 2)
        rig.controller.triggerStop(reason: .manual)
        #expect(rig.waitForAck())
        let logs = rig.order.values.filter { $0.hasPrefix("log ") }
        #expect(logs == ["log " + StopRelease.failureLine(count: 1)])
        #expect(
            StopRelease.failureLine(count: 1) == "hc-client: stop: 1 held key or button could not be released"
        )
        #expect(
            StopRelease.failureLine(count: 3)
                == "hc-client: stop: 3 held keys or buttons could not be released")
        #expect(rig.order.values.last == "ack manual")
        #expect(rig.ledger.held.map(\.input) == [.key(5)])
    }

    @Test func acknowledgeRunsAfterTheLedgerLockIsReleased() {
        let probed = Recorder()
        let rig = Rig(onAck: { ledger in
            probed.add("held \(ledger.held.count)")
            probed.add("up \(ledger.up(.key(6), pid: 4242, agent: "agt_cli"))")
        })
        rig.ledger.down(.key(6), pid: 4242, agent: "agt_cli")
        rig.controller.triggerStop(reason: .manual)
        #expect(rig.waitForAck())
        // Returning at all proves the lock was free; after the seal an up of a released key is refused.
        #expect(probed.values == ["held 0", "up sealed"])
    }

    @Test func stopReleaseNeverResetsTheLatch() throws {
        let file = ClientPaths.sources.appendingPathComponent("StopRelease.swift")
        let text = try ClientPaths.read(file)
        #expect(!text.contains("reset"))
        #expect(!text.contains(".post("))
    }
}

/// "cmd", "shift", "key(3)", "left", ...
private func describe(_ input: HeldInput) -> String {
    switch input {
    case .modifier(.command): "cmd"
    case .modifier(.shift): "shift"
    case .modifier(let other): "\(other)"
    case .key(let code): "key(\(code))"
    case .button(let button): "\(button)"
    }
}

/// "shift up {cmd} 4242": input, direction, flags held after the event, pid.
private func describe(_ event: InputEvent) -> String {
    let flags = Modifier.allCases.filter(event.flags.contains).map { describe(.modifier($0)) }
    return
        "\(describe(event.input)) \(event.down ? "down" : "up") {\(flags.joined(separator: ","))} \(event.pid)"
}

/// A thread-safe list of strings.
final class Recorder: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [String] = []

    func add(_ item: String) { lock.withLock { items.append(item) } }

    var values: [String] { lock.withLock { items } }
}
