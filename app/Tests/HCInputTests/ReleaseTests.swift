import Foundation
import HCInput
import HCInputTestSupport
import Testing

/// Release on stop: LIFO, seal, idempotency, timing, failure (contract "Release on stop", Rev 2).
extension HCInputTests {
    @Test func cmdShiftReleaseAsShiftUpThenCmdUpAndEmptyTheLedger() {
        let rig = LedgerRig()
        rig.ledger.down(.modifier(.command), pid: pidA, agent: agent)
        rig.ledger.down(.modifier(.shift), pid: pidA, agent: agent)
        let report = rig.ledger.releaseAll()
        #expect(
            rig.sink.events.map(spell) == [
                "cmd↓{cmd}@4242", "shift↓{cmd,shift}@4242", "shift↑{cmd}@4242", "cmd↑{}@4242",
            ])
        #expect(report.released.map(\.input) == [.modifier(.shift), .modifier(.command)])
        #expect(report.failed.isEmpty)
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func mixedInputsReleaseLastInFirstOut() {
        let rig = LedgerRig()
        rig.ledger.down(.key(0), pid: pidA, agent: agent)
        rig.ledger.down(.modifier(.command), pid: pidA, agent: agent)
        rig.ledger.down(.button(.left), pid: pidA, agent: agent, at: InputPoint(x: 7, y: 8))
        rig.ledger.releaseAll()
        #expect(
            Array(rig.sink.events.map(spell).suffix(3)) == [
                "left↑{cmd}@4242 at 7,8", "cmd↑{}@4242", "k0↑{}@4242",
            ])
    }

    @Test func releaseFlagsAreComputedPerPid() {
        let rig = LedgerRig()
        rig.ledger.down(.modifier(.control), pid: pidB, agent: agent)
        rig.ledger.down(.key(2), pid: pidA, agent: agent)
        rig.ledger.releaseAll()
        #expect(
            rig.sink.events.map(spell) == ["ctrl↓{ctrl}@5151", "k2↓{}@4242", "k2↑{}@4242", "ctrl↑{}@5151"])
    }

    @Test func releaseWithinBudgetOnFakeClock() {
        let rig = LedgerRig(step: 0.001)
        rig.ledger.down(.modifier(.command), pid: pidA, agent: agent)
        rig.ledger.down(.modifier(.shift), pid: pidA, agent: agent)
        #expect(abs(rig.ledger.releaseAll().elapsed - 0.002) < 1e-9)

        let big = LedgerRig(step: 0.001)
        let buttons: [MouseButton] = [.left, .right, .other(3)]
        for index in 0..<32 {
            let pid = index.isMultiple(of: 2) ? pidA : pidB
            let input: HeldInput =
                index < 3
                ? .button(buttons[index])
                : index < 8
                    ? .modifier(Modifier.allCases[index - 3])
                    : .key(UInt16(index))
            big.ledger.down(input, pid: pid, agent: agent, at: InputPoint(x: 1, y: 1))
        }
        #expect(big.ledger.held.count == 32)
        let report = big.ledger.releaseAll()
        #expect(report.elapsed <= 0.1)
        #expect(report.released.count == 32)
        #expect(big.sink.events.filter { !$0.down }.count == 32)
    }

    /// The timing evidence for this feature: 32 held released by the ledger in under 100 ms wall
    /// clock with a fake sink. The real-device number is owed by the L2 bench.
    @Test func releaseOf32HeldIsUnder100msWallClock() {
        let sink = FakeEventSink()
        let ledger = HeldLedger(sink: sink, processStart: FakeProcessStarts.alwaysRunning)
        for code in 0..<32 { ledger.down(.key(UInt16(code)), pid: pidA, agent: agent) }
        let start = ProcessInfo.processInfo.systemUptime
        let report = ledger.releaseAll()
        let wall = ProcessInfo.processInfo.systemUptime - start
        #expect(wall < 0.1)
        #expect(report.elapsed < 0.1)
        #expect(report.released.count == 32)
    }

    @Test func emptyLedgerReleasePostsNothing() {
        let rig = LedgerRig()
        let report = rig.ledger.releaseAll()
        #expect(report.released.isEmpty && report.failed.isEmpty)
        #expect(rig.sink.attempts == 0)
    }

    @Test func secondReleaseIsANoOp() {
        let rig = LedgerRig()
        rig.ledger.down(.key(6), pid: pidA, agent: agent)
        rig.ledger.releaseAll()
        let before = rig.sink.attempts
        let again = rig.ledger.releaseAll()
        #expect(rig.sink.attempts == before)
        #expect(again.released.isEmpty && again.failed.isEmpty)
    }

    /// Security review MEDIUM: after the seal, `up` only releases what the ledger holds.
    @Test func sealRefusesDownsAndUpsOfAnythingNotHeld() {
        let rig = LedgerRig()
        rig.ledger.releaseAll()
        #expect(rig.ledger.down(.key(7), pid: pidA, agent: agent) == .sealed)
        #expect(rig.ledger.held.isEmpty)
        #expect(rig.ledger.up(.key(7), pid: pidA, agent: agent) == .sealed)
        #expect(
            rig.ledger.up(.button(.left), pid: pidA, agent: agent, at: InputPoint(x: 500, y: 300)) == .sealed)
        #expect(rig.sink.attempts == 0)
    }

    // R3 drags (2026-12-26): a live up goes where the caller says (the drag's end), never only where it began
    @Test func aLiveUpGoesToTheCallersPoint() {
        let rig = LedgerRig()
        rig.ledger.down(.button(.left), pid: pidA, agent: agent, at: InputPoint(x: 1, y: 2))
        #expect(
            rig.ledger.up(.button(.left), pid: pidA, agent: agent, at: InputPoint(x: 500, y: 300)) == .posted)
        #expect(rig.sink.events.map(spell) == ["left↓{}@4242 at 1,2", "left↑{}@4242 at 500,300"])
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func stoppedLatchRefusesUpsOfAnythingNotHeldAndReleasesHeldAtTheirPoint() {
        let stopped = Box(false)
        let rig = LedgerRig(isStopped: { stopped.get })
        rig.ledger.down(.button(.left), pid: pidA, agent: agent, at: InputPoint(x: 1, y: 2))
        stopped.update { $0 = true }
        #expect(
            rig.ledger.up(.button(.right), pid: pidA, agent: agent, at: InputPoint(x: 500, y: 300)) == .sealed
        )
        #expect(rig.ledger.up(.button(.left), pid: pidB, agent: agent) == .sealed)
        #expect(
            rig.ledger.up(.button(.left), pid: pidA, agent: agent, at: InputPoint(x: 500, y: 300)) == .posted)
        #expect(rig.sink.events.map(spell) == ["left↓{}@4242 at 1,2", "left↑{}@4242 at 1,2"])
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func heldEntryCanStillBeReleasedByUpAfterTheSeal() {
        let rig = LedgerRig()
        rig.ledger.down(.key(7), pid: pidA, agent: agent)
        rig.sink.fail(.init(.key(7), down: false), times: 2)
        rig.ledger.releaseAll()
        #expect(rig.ledger.up(.key(7), pid: pidA, agent: agent) == .posted)
        #expect(rig.ledger.held.isEmpty)
        #expect(rig.ledger.up(.key(7), pid: pidA, agent: agent) == .sealed)
    }

    @Test func stoppedLatchSealsDownsBeforeTheRelease() {
        let stopped = Box(false)
        let rig = LedgerRig(isStopped: { stopped.get })
        #expect(rig.ledger.down(.modifier(.command), pid: pidA, agent: agent) == .posted)
        stopped.update { $0 = true }
        #expect(rig.ledger.down(.key(45), pid: pidA, agent: agent) == .sealed)
        #expect(rig.ledger.held.map(\.input) == [.modifier(.command)])
        rig.ledger.releaseAll()
        #expect(rig.sink.events.map(spell) == ["cmd↓{cmd}@4242", "cmd↑{}@4242"])
    }

    @Test func releaseWaitsForAnInFlightDownThenReleasesIt() {
        let entered = DispatchSemaphore(value: 0)
        let proceed = DispatchSemaphore(value: 0)
        let first = Box(true)
        let rig = LedgerRig(onPost: { _ in
            var block = false
            first.update { value in
                block = value
                value = false
            }
            if block {
                entered.signal()
                _ = proceed.wait(timeout: .now() + 5)
            }
        })
        let downDone = DispatchSemaphore(value: 0)
        let releaseDone = DispatchSemaphore(value: 0)
        DispatchQueue.global().async {
            rig.ledger.down(.key(8), pid: pidA, agent: agent)
            downDone.signal()
        }
        #expect(entered.wait(timeout: .now() + 2) == .success)
        DispatchQueue.global().async {
            rig.ledger.releaseAll()
            releaseDone.signal()
        }
        #expect(releaseDone.wait(timeout: .now() + 0.05) == .timedOut)
        proceed.signal()
        #expect(downDone.wait(timeout: .now() + 2) == .success)
        #expect(releaseDone.wait(timeout: .now() + 2) == .success)
        #expect(rig.sink.events.map(spell) == ["k8↓{}@4242", "k8↑{}@4242"])
        #expect(rig.ledger.down(.key(9), pid: pidA, agent: agent) == .sealed)
    }

    @Test func oneFailedUpIsRetriedAndOthersStillPost() {
        let rig = LedgerRig()
        rig.ledger.down(.modifier(.command), pid: pidA, agent: agent)
        rig.ledger.down(.modifier(.shift), pid: pidA, agent: agent)
        rig.sink.fail(.init(.modifier(.shift), down: false))
        let report = rig.ledger.releaseAll()
        #expect(report.failed.isEmpty)
        #expect(Set(report.released.map(\.input)) == [.modifier(.shift), .modifier(.command)])
        let ups = rig.sink.events.filter { !$0.down }.map(\.input)
        #expect(ups == [.modifier(.command), .modifier(.shift)])
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func twiceFailedUpStaysHeldAndALaterReleaseRetriesIt() {
        let rig = LedgerRig()
        rig.ledger.down(.modifier(.command), pid: pidA, agent: agent)
        rig.ledger.down(.modifier(.shift), pid: pidA, agent: agent)
        rig.sink.fail(.init(.modifier(.shift), down: false), times: 2)
        let report = rig.ledger.releaseAll()
        #expect(
            report.failed == [HeldEntry(input: .modifier(.shift), pid: pidA, agent: agent, startMs: start)])
        #expect(report.released.map(\.input) == [.modifier(.command)])
        #expect(rig.ledger.held.map(\.input) == [.modifier(.shift)])
        let retry = rig.ledger.releaseAll()
        #expect(retry.released.map(\.input) == [.modifier(.shift)])
        #expect(retry.failed.isEmpty)
        #expect(rig.ledger.held.isEmpty)
        #expect(rig.sink.events.filter { !$0.down }.map(\.input) == [.modifier(.command), .modifier(.shift)])
    }
}
