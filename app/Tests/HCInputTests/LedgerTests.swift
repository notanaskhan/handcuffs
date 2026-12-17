import Foundation
import HCInput
import HCInputTestSupport
import Testing

/// Recording downs and ups (contract "Recording", Rev 2 items 1–3).
extension HCInputTests {
    @Test func downsAreRecordedWithPidAgentAndOrder() {
        let rig = LedgerRig()
        #expect(rig.ledger.down(.modifier(.command), pid: pidA, agent: agent) == .posted)
        #expect(rig.ledger.down(.key(45), pid: pidA, agent: "agt_two") == .posted)
        #expect(
            rig.ledger.held == [
                HeldEntry(input: .modifier(.command), pid: pidA, agent: agent, startMs: start),
                HeldEntry(input: .key(45), pid: pidA, agent: "agt_two", startMs: start),
            ])
        #expect(rig.sink.events.map(spell) == ["cmd↓{cmd}@4242", "k45↓{cmd}@4242"])
    }

    @Test func repeatDownKeepsOneEntryAndReleasesOnce() {
        let rig = LedgerRig()
        rig.ledger.down(.key(0), pid: pidA, agent: agent)
        rig.ledger.down(.modifier(.shift), pid: pidA, agent: agent)
        rig.ledger.down(.key(0), pid: pidA, agent: agent)
        #expect(rig.ledger.held.map(\.input) == [.key(0), .modifier(.shift)])
        rig.ledger.releaseAll()
        #expect(
            rig.sink.events.map(spell) == [
                "k0↓{}@4242", "shift↓{shift}@4242", "k0↓{shift}@4242", "shift↑{}@4242", "k0↑{}@4242",
            ])
    }

    @Test func sameKeyOnTwoPidsIsTwoEntriesReleasedToEachPid() {
        let rig = LedgerRig()
        rig.ledger.down(.key(1), pid: pidA, agent: agent)
        rig.ledger.down(.key(1), pid: pidB, agent: agent)
        #expect(rig.ledger.held.count == 2)
        rig.ledger.releaseAll()
        #expect(Array(rig.sink.events.map(spell).suffix(2)) == ["k1↑{}@5151", "k1↑{}@4242"])
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func buttonsReleaseAtTheirRecordedPointToTheirPid() {
        let rig = LedgerRig()
        rig.ledger.down(.button(.left), pid: pidA, agent: agent, at: InputPoint(x: 10, y: 20))
        rig.ledger.down(.button(.right), pid: pidA, agent: agent, at: InputPoint(x: 30, y: 40))
        rig.ledger.down(.button(.other(4)), pid: pidB, agent: agent, at: InputPoint(x: 5, y: 6))
        rig.ledger.down(.button(.left), pid: pidA, agent: agent, at: InputPoint(x: 11, y: 21))
        #expect(rig.ledger.held.first?.location == InputPoint(x: 11, y: 21))
        rig.ledger.releaseAll()
        #expect(
            Array(rig.sink.events.map(spell).suffix(3)) == [
                "b4↑{}@5151 at 5,6", "right↑{}@4242 at 30,40", "left↑{}@4242 at 11,21",
            ])
    }

    @Test func buttonEventsCarryTheHeldModifiers() {
        let rig = LedgerRig()
        rig.ledger.down(.modifier(.option), pid: pidA, agent: agent)
        rig.ledger.down(.button(.left), pid: pidA, agent: agent, at: InputPoint(x: 1, y: 2))
        rig.ledger.up(.button(.left), pid: pidA, agent: agent)
        #expect(
            rig.sink.events.map(spell) == [
                "opt↓{opt}@4242", "left↓{opt}@4242 at 1,2", "left↑{opt}@4242 at 1,2",
            ])
    }

    @Test func invalidButtonsAndModifierKeycodesAreNeverRecordedOrPosted() {
        let rig = LedgerRig()
        for number: UInt8 in [0, 1, 32, 255] {
            #expect(rig.ledger.down(.button(.other(number)), pid: pidA, agent: agent) == .invalid)
            #expect(rig.ledger.up(.button(.other(number)), pid: pidA, agent: agent) == .invalid)
        }
        for code: UInt16 in 54...63 {
            #expect(rig.ledger.down(.key(code), pid: pidA, agent: agent) == .invalid)
            #expect(rig.ledger.up(.key(code), pid: pidA, agent: agent) == .invalid)
        }
        #expect(
            rig.ledger.down(.button(.other(2)), pid: pidA, agent: agent, at: InputPoint(x: 1, y: 1))
                == .posted)
        #expect(
            rig.ledger.down(.button(.other(31)), pid: pidA, agent: agent, at: InputPoint(x: 1, y: 1))
                == .posted)
        #expect(rig.ledger.down(.key(53), pid: pidA, agent: agent) == .posted)
        #expect(rig.ledger.down(.key(64), pid: pidA, agent: agent) == .posted)
        #expect(rig.sink.attempts == 4)
        #expect(rig.ledger.held.count == 4)
    }

    @Test func upRemovesTheEntryAndPostsRemainingFlags() {
        let rig = LedgerRig()
        rig.ledger.down(.modifier(.command), pid: pidA, agent: agent)
        rig.ledger.down(.modifier(.shift), pid: pidA, agent: agent)
        #expect(rig.ledger.up(.modifier(.command), pid: pidA, agent: agent) == .posted)
        #expect(rig.ledger.held.map(\.input) == [.modifier(.shift)])
        #expect(rig.sink.events.last.map(spell) == "cmd↑{shift}@4242")
        #expect(rig.ledger.up(.key(9), pid: pidA, agent: agent) == .posted)
        #expect(rig.sink.events.last.map(spell) == "k9↑{shift}@4242")
    }

    @Test func failedDownKeepsTheEntryForRelease() {
        let rig = LedgerRig()
        rig.sink.fail(.init(.key(3), down: true))
        #expect(rig.ledger.down(.key(3), pid: pidA, agent: agent) == .failed)
        #expect(rig.ledger.held.map(\.input) == [.key(3)])
        let report = rig.ledger.releaseAll()
        #expect(rig.sink.events.map(spell) == ["k3↑{}@4242"])
        #expect(report.released.map(\.input) == [.key(3)])
    }

    @Test func failedUpKeepsTheEntryBeforeTheSeal() {
        let rig = LedgerRig()
        rig.ledger.down(.key(4), pid: pidA, agent: agent)
        rig.sink.fail(.init(.key(4), down: false))
        #expect(rig.ledger.up(.key(4), pid: pidA, agent: agent) == .failed)
        #expect(rig.ledger.held.map(\.input) == [.key(4)])
        let report = rig.ledger.releaseAll()
        #expect(report.failed.isEmpty)
        #expect(rig.ledger.held.isEmpty)
        #expect(rig.sink.events.map(spell) == ["k4↓{}@4242", "k4↑{}@4242"])
    }

    @Test func failedUpKeepsTheEntryAfterTheSeal() {
        let rig = LedgerRig()
        rig.ledger.down(.key(5), pid: pidA, agent: agent)
        rig.sink.fail(.init(.key(5), down: false), times: 2)
        #expect(rig.ledger.releaseAll().failed.map(\.input) == [.key(5)])
        rig.sink.fail(.init(.key(5), down: false))
        #expect(rig.ledger.up(.key(5), pid: pidA, agent: agent) == .failed)
        #expect(rig.ledger.held.map(\.input) == [.key(5)])
        #expect(rig.ledger.releaseAll().released.map(\.input) == [.key(5)])
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func concurrentDownsAndUpsGiveExactCounts() {
        let rig = LedgerRig()
        let threads = 8
        let explicitUps = Box(0)
        DispatchQueue.concurrentPerform(iterations: threads) { thread in
            let pid = Int32(1000 + thread)
            var ups = 0
            for step in 0..<100 {
                let key = HeldInput.key(UInt16(step % 8))
                rig.ledger.down(key, pid: pid, agent: agent)
                if step % 3 == 0 {
                    rig.ledger.up(key, pid: pid, agent: agent)
                    ups += 1
                }
            }
            explicitUps.update { $0 += ups }
        }
        let heldAtRelease = rig.ledger.held.count
        // Per thread (its own pid, 8 keys so 8 threads fill the 64-entry cap at most): a key ends held
        // unless its last press was followed by an up.
        var lastPress: [Int: Int] = [:]
        for step in 0..<100 { lastPress[step % 8] = step }
        let expectedHeld = threads * lastPress.values.filter { $0 % 3 != 0 }.count
        #expect(heldAtRelease == expectedHeld)
        rig.ledger.releaseAll()
        let events = rig.sink.events
        #expect(events.filter(\.down).count == threads * 100)
        #expect(events.filter { !$0.down }.count == explicitUps.get + heldAtRelease)
        #expect(rig.ledger.held.isEmpty)
    }
}
