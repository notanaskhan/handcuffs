import Foundation
import HCAccess
import HCClient
import HCInput
import HCProtocol
import HCStop
import Testing

/// F049 test step 1 (each failing condition → `refused` with a specific reason, zero effects) and test step
/// 3 (the order: stopped first), contract § 2.1, § 4 and Rev 2 V1/V9/V14. FakeWorld only: no real input.
@Suite(.serialized) struct ActChecksTests {
    static let target = "fp_000000000000000c"

    func noEffects(_ rig: ActRig) {
        #expect(rig.sink.attempts == 0)
        #expect(rig.fake.writes.isEmpty && rig.fake.opens.isEmpty)
    }

    @Test func aValidKeysActPassesAndPosts() throws {
        let rig = ActRig()
        let outcome = rig.answer(try rig.act())
        #expect(outcome.status == .verified)
        #expect(rig.sink.events.count == 6)
    }

    // MARK: - one refusal per row

    @Test func stoppedIsRefusedStopped() throws {
        let rig = ActRig()
        rig.latch.trigger(reason: .manual)
        #expect(rig.refused(try rig.act()) == .stopped)
        noEffects(rig)
    }

    @Test func notArmedIsRefusedNotArmed() throws {
        let rig = ActRig(armed: false)
        #expect(rig.refused(try rig.act()) == .notArmed)
        noEffects(rig)
    }

    @Test func aBadMacIsBadTicket() throws {
        let rig = ActRig()
        rig.fake.ticketOK = false
        #expect(rig.refused(try rig.act()) == .badTicket)
        noEffects(rig)
    }

    @Test func liveFalseIsBadTicket() throws {
        let rig = ActRig()
        var message = try rig.act()
        var body = rig.body(message)
        body.live = false
        message.body = .act(body)
        #expect(rig.refused(message) == .badTicket)  // mutant M44
    }

    @Test func aLaunchWhoseBundleDiffersFromTheAppIsBadTicket() throws {
        let rig = ActRig()
        var message = try rig.act(.launch(bundleId: "com.apple.Safari"))
        var body = rig.body(message)
        body.app.pid = nil
        message.body = .act(body)
        #expect(rig.refused(message) == .badTicket)  // mutant M43
        noEffects(rig)
    }

    @Test func anotherArmIdIsBadTicket() throws {
        let rig = ActRig()
        var message = try rig.act()
        var body = rig.body(message)
        body.armId = "msg_otherarmperiod1"
        message.body = .act(body)
        #expect(rig.refused(message) == .badTicket)  // mutant M7
    }

    @Test func expiredByOneNanosecondAndTheBoundary() throws {
        let rig = ActRig()
        #expect(rig.refused(try rig.act(id: "act_boundary01", expiresIn: 0)) == nil)  // now == expires passes
        let late = ActRig()
        #expect(late.refused(try late.act(expiresIn: -1)) == .expired)  // mutants M4, M5
        let future = ActRig()
        #expect(future.refused(try future.act(expiresIn: 2_000_000_001)) == .expired)  // mutant M6
    }

    @Test func aReplayIsReplayedAndAForgedCopyBurnsNothing() throws {
        let rig = ActRig()
        rig.fake.ticketOK = false
        #expect(rig.refused(try rig.act(id: "act_once0001")) == .badTicket)
        rig.fake.ticketOK = true
        #expect(rig.answer(try rig.act(id: "act_once0001")).status == .verified)  // mutant M3
        #expect(rig.refused(try rig.act(id: "act_once0001")) == .replayed)
    }

    @Test func bringForwardInProgressIsBusy() throws {
        let rig = ActRig()
        rig.fake.bringForwardBusy = true
        #expect(rig.refused(try rig.act()) == .busy)  // mutant M9
    }

    @Test func privateModeRefusesAnotherApp() throws {
        let rig = ActRig()
        rig.fake.privacy = .app("com.apple.TextEdit")
        #expect(rig.refused(try rig.act()) == .privateMode)
        let launch = ActRig()
        launch.fake.privacy = .app("com.apple.TextEdit")
        var message = try launch.act(.launch(bundleId: "com.apple.Notes"))
        var body = launch.body(message)
        body.app.pid = nil
        message.body = .act(body)
        #expect(launch.refused(message) == .privateMode)  // mutant M10
        noEffects(launch)
    }

    @Test func ownAppIsWrongApp() throws {
        let rig = ActRig()
        rig.fake.ownPIDs = [ActRig.pid]
        #expect(rig.refused(try rig.act()) == .wrongApp)
    }

    /// F179's PreActReach owns pid identity (verified pid, bundle and launch date) and the stage rule: a reused
    /// pid, another app or an unobserved pid all read `unreachable` there, before any effect.
    @Test func preActReachRefusalIsUnreachable() throws {
        let rig = ActRig()
        rig.fake.preActOK = false
        #expect(rig.refused(try rig.act()) == .unreachable)  // mutant M11 (pid reuse lives in PreActReach)
        #expect(rig.fake.preActApps.map(\.bundleId) == ["com.apple.Notes"])
        let unobserved = ActRig()
        var message = try unobserved.act()
        var body = unobserved.body(message)
        body.app.pid = 4343
        message.body = .act(body)
        #expect(unobserved.refused(message) == .unreachable)  // no step record for the pid: never reachable
        #expect(unobserved.sink.attempts == 0)
    }

    /// F179 security note for F049: PreActReach runs once per act, before any sink call, and the latch and
    /// Live are read again after it, right before the effect.
    @Test func preActRunsOnceBeforeAnyPostAndStopAfterItWins() throws {
        let rig = ActRig()
        #expect(rig.answer(try rig.act()).status == .verified)
        let calls = rig.fake.calls
        #expect(calls.filter { $0 == "preAct" }.count == 1)
        let stopped = ActRig()
        let stoppedLatch = stopped.latch
        stopped.fake.hooks["preAct"] = { stoppedLatch.trigger(reason: .doubleEsc) }
        #expect(stopped.refused(try stopped.act()) == .stopped)
        #expect(stopped.sink.attempts == 0)
    }

    @Test func aChangedOrUnknownFrontmostIsFocusChanged() throws {
        let rig = ActRig()
        rig.fake.frontmost = 101
        #expect(rig.refused(try rig.act()) == .focusChanged)  // mutant M12
        let unknown = ActRig()
        unknown.fake.frontmost = nil
        #expect(unknown.refused(try unknown.act()) == .focusChanged)  // mutant M45
    }

    @Test func notReachableIsUnreachable() throws {
        let rig = ActRig()
        rig.fake.preActOK = false
        #expect(rig.refused(try rig.act()) == .unreachable)
        noEffects(rig)
    }

    @Test func settledReadSameBoundsNeedsNoSecondRead() throws {
        let rig = ActRig()
        _ = rig.answer(try rig.act())
        #expect(!rig.fake.calls.contains("sleep"))
    }

    @Test func settledReadMovedWindowIsUnreachable() throws {
        let rig = ActRig()
        rig.fake.bounds = [Rect(x: 23, y: 207, w: 484, h: 429)]  // an animation frame (F179 R13)
        rig.fake.secondBounds = [Rect(x: 40, y: 198, w: 655, h: 556)]
        #expect(rig.refused(try rig.act()) == .unreachable)  // mutant M14
        #expect(rig.fake.calls.filter { $0 == "preAct" }.count == 2)  // the settled read is PreActReach again
    }

    @Test func settledReadAtRestAfterAMovePasses() throws {
        let rig = ActRig()
        rig.fake.bounds = [Rect(x: 40, y: 198, w: 655, h: 556)]
        #expect(rig.refused(try rig.act()) == nil)
    }

    @Test func aGenFromTheFutureIsStaleAndAnOlderOneIsFine() throws {
        let rig = ActRig()
        var message = try rig.act()
        var body = rig.body(message)
        body.gen = 42
        message.body = .act(body)
        #expect(rig.refused(message) == .stale)
        let older = ActRig()
        older.steps.noteGen(60)  // the table was re-observed since the judged gen 41 (F179 R4)
        #expect(older.refused(try older.act()) == nil)  // mutant M17
    }

    @Test func aMissingOrTwinTargetIsStaleAndNeverByRef() throws {
        let insert = ActArgs.insert(text: "cd", at: .selection)
        let rig = ActRig()
        #expect(rig.refused(try rig.act(insert, target: "fp_00000000000000ff")) == .stale)
        let twin = ActRig()
        twin.fake.rows?.append(
            ActWorld.WalkedRow(node: node(9), fingerprint: Self.target, role: "AXTextField", secure: false))
        #expect(twin.refused(try twin.act(insert, target: Self.target)) == .stale)  // mutant M16
        noEffects(twin)
    }

    @Test func secureTargetOrSecureInputIsSecureField() throws {
        let rig = ActRig()
        rig.fake.rows?[1].secure = true
        #expect(
            rig.refused(try rig.act(.insert(text: "x", at: .selection), target: Self.target)) == .secureField)
        let input = ActRig()
        input.fake.secureInput = true
        #expect(input.refused(try input.act()) == .secureField)
        noEffects(input)
    }

    @Test func focusInAnotherProcessIsWrongApp() throws {
        let rig = ActRig()
        rig.fake.focus = .element(node(3), owner: 99)  // a SecurityAgent sheet took key focus
        #expect(rig.refused(try rig.act()) == .wrongApp)  // mutant M19
        noEffects(rig)
    }

    @Test func aMovedFocusIsFocusChanged() throws {
        let rig = ActRig()
        rig.fake.focus = .element(node(1), owner: ActRig.pid)
        #expect(rig.refused(try rig.act()) == .focusChanged)
        let unreadable = ActRig()
        unreadable.fake.focus = .unreadable
        #expect(unreadable.refused(try unreadable.act()) == .focusChanged)
    }

    /// Rev 2 V9: without a judged focus, keys need cmd/ctrl and a focused element that isn't a text field.
    @Test func nullFocusFpRules() throws {
        let typing = ActRig()
        #expect(typing.refused(try typing.act(.keys(combo: "a"), focusFp: nil)) == .focusChanged)
        let textField = ActRig()
        #expect(textField.refused(try textField.act(.keys(combo: "cmd+t"), focusFp: nil)) == .focusChanged)
        let button = ActRig()
        button.fake.focus = .element(node(1), owner: ActRig.pid)
        #expect(button.refused(try button.act(.keys(combo: "cmd+t"), focusFp: nil)) == nil)
        let none = ActRig()
        none.fake.focus = .none
        #expect(none.refused(try none.act(.keys(combo: "cmd+t"), focusFp: nil)) == nil)
        let noneInsert = ActRig()
        noneInsert.fake.focus = .none
        #expect(
            noneInsert.refused(
                try noneInsert.act(.insert(text: "x", at: .selection), target: Self.target, focusFp: nil))
                == .focusChanged)
        let unknownRow = ActRig()
        unknownRow.fake.focus = .element(node(7), owner: ActRig.pid)  // not in the walk: no fingerprint
        #expect(unknownRow.refused(try unknownRow.act()) == .focusChanged)
    }

    @Test func systemCombosAreWrongAppAndShortcutsPass() throws {
        for combo in ["cmd+tab", "cmd+space", "cmd+opt+shift+q", "cmd+opt+shift+esc", "ctrl+left", "ctrl+f3"]
        {
            let rig = ActRig()
            #expect(rig.refused(try rig.act(.keys(combo: combo))) == .wrongApp, "\(combo)")
            #expect(rig.sink.attempts == 0)
        }
        for combo in ["cmd+q", "cmd+w", "cmd+t", "cmd+l", "cmd+n"] {
            let rig = ActRig()
            #expect(rig.refused(try rig.act(.keys(combo: combo))) == nil, "\(combo)")
        }
    }

    // MARK: - order (test step 3)

    /// Every check fails at once: `stopped`. Clearing them one at a time yields each next reason in order.
    @Test func ladderOrder() throws {
        let rig = ActRig()
        let message = try rig.act(expiresIn: -1)
        rig.latch.trigger(reason: .manual)
        _ = rig.arming.end()
        var expected: [ActReason] = [.stopped]
        #expect(rig.refused(message) == .stopped)
        #expect(rig.sink.attempts == 0)
        // The same act on a fresh rig per rung (a passed replay check records the id).
        let rungs: [(ActReason, (ActRig) -> Void)] = [
            (.notArmed, { _ = $0.arming.end() }),
            (.badTicket, { $0.fake.ticketOK = false }),
            (.expired, { _ in }),
        ]
        for (reason, breakIt) in rungs {
            let fresh = ActRig()
            breakIt(fresh)
            let act = try fresh.act(expiresIn: reason == .expired ? -1 : 1_000_000_000)
            #expect(fresh.refused(act) == reason)
            expected.append(reason)
        }
        let tail: [(ActReason, (ActRig) -> Void)] = [
            (.busy, { $0.fake.bringForwardBusy = true }),
            (.privateMode, { $0.fake.privacy = .invalid }),
            (.wrongApp, { $0.fake.ownPIDs = [ActRig.pid] }),
            (.focusChanged, { $0.fake.frontmost = 7 }),
            (.unreachable, { $0.fake.preActOK = false }),
            (.secureField, { $0.fake.secureInput = true }),
        ]
        for index in tail.indices {
            let fresh = ActRig()
            for (_, breakIt) in tail[index...] { breakIt(fresh) }
            #expect(fresh.refused(try fresh.act()) == tail[index].0, "rung \(tail[index].0)")
            #expect(fresh.sink.attempts == 0)
        }
    }

    /// Rev 2 V14: a stop or a disarm during each OS-reading check wins over that check's own answer.
    @Test(arguments: ["frontmost", "preAct", "bounds", "walk", "secure", "focus"])
    func aStopDuringAnOSReadWins(_ read: String) throws {
        let rig = ActRig()
        let latch = rig.latch
        rig.fake.hooks[read] = { latch.trigger(reason: .doubleEsc) }
        #expect(rig.refused(try rig.act()) == .stopped)  // mutants M2, M36
        #expect(rig.sink.attempts == 0)
        let disarm = ActRig()
        let arming = disarm.arming
        disarm.fake.hooks[read] = { _ = arming.end() }
        #expect(disarm.refused(try disarm.act()) == .notArmed)
        #expect(disarm.sink.attempts == 0)
    }

    @Test func aDisarmDuringTheTargetWalkWritesNothing() throws {
        let rig = ActRig()
        let arming = rig.arming
        rig.fake.hooks["walk"] = { _ = arming.end() }
        #expect(
            rig.refused(try rig.act(.insert(text: "x", at: .selection), target: Self.target)) == .notArmed)
        noEffects(rig)
    }

    @Test func queuedActsAfterAStopAreAllRefused() throws {
        let rig = ActRig()
        let acts = try (1...3).map { try rig.act(id: "act_queued\($0)") }
        rig.latch.trigger(reason: .doubleEsc)
        #expect(acts.map(rig.refused) == [.stopped, .stopped, .stopped])
        #expect(rig.sink.attempts == 0)
    }
}
