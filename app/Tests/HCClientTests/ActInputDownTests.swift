import Foundation
import HCAccess
import HCClient
import HCInput
import HCProtocol
import HCStop
import Testing

/// F120 (contract § 0.7 as moved by Rev 1 E2; spec S-7): row 9b. No input is posted while a user key or mouse
/// button is physically down. The wait comes right after row 9 (own app) and before every OS-reading row 10–17,
/// so those rows read fresh facts after it; after a non-zero wait the expiry is judged again. FakeWorld only.
@Suite(.serialized) struct ActInputDownTests {
    @Test func nothingDownMeansNoWaitAtAll() throws {
        let rig = ActRig()
        let outcome = rig.answer(try rig.act())
        #expect(outcome.status == .verified)
        let calls = rig.fake.calls
        let down = try #require(calls.firstIndex(of: "inputDown"))
        #expect(calls[down + 1] != "sleep")  // released at once: zero sleeps from 9b
        #expect(calls.firstIndex(of: "own")! < down)  // after row 9
        #expect(down < calls.firstIndex(of: "frontmost")!)  // before row 10/11
    }

    @Test func aKeyReleasedDuringTheWaitPassesAfterIt() throws {
        let rig = ActRig()
        rig.fake.inputDownReads = 5
        let outcome = rig.answer(try rig.act())
        #expect(outcome.status == .verified)
        #expect(rig.fake.calls.filter { $0 == "inputDown" }.count == 6)
    }

    @Test func aKeyHeldForTheWholeWaitIsBusyWithNothingPosted() throws {
        let rig = ActRig()
        rig.fake.inputDownReads = 10_000
        let start = rig.fake.now
        #expect(rig.refused(try rig.act(expiresIn: 1_900_000_000)) == .busy)
        #expect(rig.sink.attempts == 0)
        let waited = rig.fake.now - start
        #expect(waited >= 1_000_000_000 && waited < 1_100_000_000)  // the bound is 1000 ms, then refused
        #expect(!rig.fake.calls.contains("frontmost"))  // no OS row ran
    }

    @Test func theExpiryIsJudgedAgainAfterTheWait() throws {
        let rig = ActRig()
        rig.fake.inputDownReads = 10  // 200 ms of waiting
        #expect(rig.refused(try rig.act(expiresIn: 100_000_000)) == .expired)
        #expect(rig.sink.attempts == 0)
    }

    @Test func aFocusChangeDuringTheWaitIsSeenByTheLaterRows() throws {
        let rig = ActRig()
        rig.fake.inputDownReads = 3
        rig.fake.hooks["inputDown"] = { [fake = rig.fake] in
            fake.lock.withLock { fake.focus = .element(node(1), owner: ActRig.pid) }
        }
        #expect(rig.refused(try rig.act()) == .focusChanged)
        #expect(rig.sink.attempts == 0)
    }

    @Test func aStopDuringTheWaitWins() throws {
        let rig = ActRig()
        rig.fake.inputDownReads = 10_000
        rig.fake.hooks["inputDown"] = { [latch = rig.latch] in latch.trigger(reason: .manual) }
        #expect(rig.refused(try rig.act()) == .stopped)
        #expect(rig.sink.attempts == 0)
    }

    @Test func theRealWiringPassesTheRealProbe() throws {
        let source = try String(
            contentsOf: Self.sources.appending(path: "HCClient/ActWiring.swift"), encoding: .utf8)
        #expect(
            source.contains(
                "userInputDown: { Hands.busy(UserInput.state(), sinceInputMs: UserInput.msSinceInput()) }"))
        let cu = try String(
            contentsOf: Self.sources.appending(path: "HCClient/CuWiring.swift"), encoding: .utf8)
        #expect(cu.contains("userInputDown: { Self.handsDown(screen: screen, ledger: ledger) }"))
        let probe = try String(
            contentsOf: Self.sources.appending(path: "HCClient/UserInput.swift"), encoding: .utf8)
        #expect(probe.contains("CGEventSource.keyState(.hidSystemState"))
        #expect(probe.contains("CGEventSource.buttonState(.hidSystemState"))
    }

    /// F120 § 0.8: v1 has no coordinate click. Nothing in the act path builds a mouse event: taps are AX presses,
    /// keys go `postToPid` to the target. If this fails, the self-window check must learn every panel frame.
    @Test func theActPathPostsNoMouseEvents() throws {
        let dir = Self.sources.appending(path: "HCClient")
        let files = try FileManager.default.contentsOfDirectory(atPath: dir.path).filter {
            $0.hasPrefix("Act") || $0 == "TextInsert.swift"
        }
        #expect(!files.isEmpty)
        for file in files {
            let text = try String(contentsOf: dir.appending(path: file), encoding: .utf8)
            for word in [".mouseDown", ".mouseUp", "leftMouse", "rightMouse", "mouseMoved", ".click("] {
                #expect(!text.contains(word), "\(file) names \(word)")
            }
        }
    }

    static let sources = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .deletingLastPathComponent()
        .deletingLastPathComponent().appending(path: "Sources")
}
