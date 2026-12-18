import Foundation
import HCAccess
import HCClient
import HCInput
import HCProtocol
import HCStop
import Testing

/// F049 test step 2 (all conditions ok → the act is executed on the fakes), § 2.5 and Rev 2 V2/V3/V5/V7/V8/V10.
@Suite(.serialized) struct ActExecutorTests {
    static let target = "fp_000000000000000c"
    static let insert = ActArgs.insert(text: "cd", at: .selection)

    // MARK: keys

    @Test func keysPostsDownsThenUpsToTheActPidOnly() throws {
        let rig = ActRig()
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .verified && outcome.reason == nil)
        let events = rig.sink.events
        #expect(
            events.map(\.input) == [
                .modifier(.command), .modifier(.shift), .key(45), .key(45),
                .modifier(.shift), .modifier(.command),
            ])  // fmt: skip
        #expect(events.map(\.down) == [true, true, true, false, false, false])
        #expect(events.allSatisfy { $0.pid == ActRig.pid })
        #expect(events[2].flags == [.command, .shift])
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func azertyMapsCmdAToThePhysicalKeyThatTypesA() throws {
        let rig = ActRig()
        let layout = FakeLayout(plain: TestLayouts.azerty)
        var world = rig.fake.world
        world.layout = layout
        let checks = ActChecks(
            latch: rig.latch, arming: rig.arming, armTag: rig.armTag, replay: rig.replay, steps: rig.steps,
            world: world)
        let message = try rig.act(.keys(combo: "cmd+a"))
        guard case .passed(let passed) = checks.run(message, rig.body(message)) else {
            Issue.record("not passed")
            return
        }
        #expect(passed.keycode == 12)  // never 0, which types q on AZERTY: cmd+q (mutant M20)
    }

    @Test func modifierAwareLayoutRefusesWhenTablesDisagree() throws {
        let rig = ActRig()
        var swapped = TestLayouts.ansi
        swapped[0] = "b"
        swapped[11] = "a"
        var world = rig.fake.world
        world.layout = FakeLayout(plain: TestLayouts.ansi, withModifiers: swapped)
        let checks = ActChecks(
            latch: rig.latch, arming: rig.arming, armTag: rig.armTag, replay: rig.replay, steps: rig.steps,
            world: world)
        let message = try rig.act(.keys(combo: "cmd+a"))
        guard case .failed(let reason) = checks.run(message, rig.body(message)) else {
            Issue.record("expected failed/unsupported")
            return
        }
        #expect(reason == .unsupported)  // mutant M42
    }

    @Test func anUnparsableComboIsUnsupportedWithNoPost() throws {
        let rig = ActRig()
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift")))
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(rig.sink.attempts == 0)
    }

    @Test func focusIsRecheckedBeforeTheKeyDown() throws {
        let rig = ActRig()
        let fake = rig.fake
        rig.between = { step in
            if step == 2 { fake.lock.withLock { fake.focus = .element(node(1), owner: ActRig.pid) } }
        }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .refused && outcome.reason == .focusChanged)  // mutant M18
        #expect(!rig.sink.events.contains { $0.input == .key(45) })
        #expect(rig.ledger.held.isEmpty)  // the modifiers were released (mutant M22)
    }

    @Test func aStopMidComboSealsDownsAndReleasesEverything() throws {
        let rig = ActRig()
        let latch = rig.latch
        let ledger = rig.ledger
        rig.between = { step in
            if step == 1 {
                latch.trigger(reason: .doubleEsc)
                _ = ledger.releaseAll()
            }
        }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .refused && outcome.reason == .stopped)
        #expect(!rig.sink.events.contains { $0.down && $0.input == .key(45) })
        #expect(rig.ledger.held.isEmpty)
    }

    /// Rev 2 V10: releaseAll between the key up and the modifier ups: the ups are `.sealed`, i.e. released.
    @Test func releaseAllBetweenKeyUpAndModifierUpsIsNotAFailure() throws {
        let rig = ActRig()
        let latch = rig.latch
        let ledger = rig.ledger
        rig.between = { step in
            if step == 4 {
                latch.trigger(reason: .manual)
                _ = ledger.releaseAll()
            }
        }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .refused && outcome.reason == .stopped)  // not ax_error (mutant M47)
        #expect(rig.endedLive == 0 && rig.ledger.held.isEmpty)
    }

    @Test func anUpThatFailsTwiceEndsLive() throws {
        let rig = ActRig()
        rig.sink.fail(.init(.modifier(.command), down: false), times: 2)
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+t")))
        #expect(outcome.status == .failed && outcome.reason == .axError)
        #expect(rig.endedLive == 1)  // mutant M23
    }

    @Test func anExpiredTicketAfterASlowWalkPostsNothing() throws {
        let rig = ActRig()
        let fake = rig.fake
        rig.fake.hooks["walk"] = { fake.lock.withLock { fake.now += 2_100_000_000 } }
        let outcome = rig.answer(try rig.act())
        #expect(outcome.status == .refused && outcome.reason == .expired)  // mutant M37
        #expect(rig.sink.attempts == 0)
    }

    // MARK: insert

    @Test func insertWritesOnceToTheTargetAndReadsBack() throws {
        let rig = ActRig()
        let outcome = rig.answer(try rig.act(Self.insert, target: Self.target))
        #expect(outcome.status == .verified)
        #expect(rig.fake.writes.map(\.0) == [3] && rig.fake.writes.map(\.1) == ["cd"])
        // F058 (intentional change, contract § 6): the insertion point is set first, at the empty caret.
        #expect(rig.fake.rangeWrites.map { [$0.0, $0.1, $0.2] } == [[3, 2, 0]])
        #expect(rig.fake.values[3] == "abcd")
        #expect(rig.sink.attempts == 0)  // never keys for text
    }

    @Test func aLyingSetIsNoEffect() throws {
        let rig = ActRig()
        rig.fake.lyingSet = true
        let outcome = rig.answer(try rig.act(Self.insert, target: Self.target))
        #expect(outcome.status == .failed && outcome.reason == .noEffect)  // mutant M27
    }

    @Test func aNonEmptySelectionIsRefusedBeforeTheWrite() throws {
        let rig = ActRig()
        rig.fake.ranges[3] = (0, 2)
        let outcome = rig.answer(try rig.act(Self.insert, target: Self.target))
        #expect(outcome.status == .failed && outcome.reason == .unsupported)  // mutant M40
        #expect(rig.fake.writes.isEmpty)
    }

    @Test func aNonEditableTargetIsUnsupportedAndNeverTyped() throws {
        let rig = ActRig()
        rig.fake.focus = .element(node(1), owner: ActRig.pid)
        let message = try rig.act(Self.insert, target: "fp_000000000000000a", focusFp: "fp_000000000000000a")
        rig.fake.settable = []
        let outcome = rig.answer(message)
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(rig.fake.writes.isEmpty && rig.sink.attempts == 0)  // mutant M26
    }

    @Test func aStopRightBeforeTheWriteWins() throws {
        let rig = ActRig()
        let latch = rig.latch
        rig.fake.hooks["settable"] = { latch.trigger(reason: .manual) }
        let outcome = rig.answer(try rig.act(Self.insert, target: Self.target))
        #expect(outcome.status == .refused && outcome.reason == .stopped)  // mutant M38
        #expect(rig.fake.writes.isEmpty)
    }

    @Test func aFocusMoveRightBeforeTheWriteWins() throws {
        let rig = ActRig()
        let fake = rig.fake
        rig.fake.hooks["settable"] = {
            fake.lock.withLock { fake.focus = .element(node(1), owner: ActRig.pid) }
        }
        let outcome = rig.answer(try rig.act(Self.insert, target: Self.target))
        #expect(outcome.status == .refused && outcome.reason == .focusChanged)  // mutant M39
        #expect(rig.fake.writes.isEmpty)
    }

    // MARK: launch

    func launchAct(_ rig: ActRig, _ bundleID: String = "com.apple.Notes") throws -> HCMessage {
        var message = try rig.act(.launch(bundleId: bundleID), focusFp: nil)
        var body = rig.body(message)
        body.app.bundleId = bundleID
        body.app.pid = nil
        message.body = .act(body)
        return message
    }

    @Test func launchOpensInTheBackgroundAndWaitsForTheKernel() throws {
        let rig = ActRig()
        rig.fake.appearAfterMs = 300
        let outcome = rig.answer(try launchAct(rig))
        #expect(outcome.status == .verified)
        #expect(rig.fake.opens.count == 1 && rig.sink.attempts == 0)
    }

    @Test func launchOfARunningAppOpensNothing() throws {
        let rig = ActRig()
        rig.fake.runningApps = ["/System/Applications/Notes.app"]
        #expect(rig.answer(try launchAct(rig)).status == .verified)
        #expect(rig.fake.opens.isEmpty)  // mutant M25
    }

    @Test func launchThatNeverAppearsTimesOut() throws {
        let rig = ActRig()
        let outcome = rig.answer(try launchAct(rig))
        #expect(outcome.status == .failed && outcome.reason == .timeout)
    }

    @Test func anUntrustedAppIsNeverOpened() throws {
        let rig = ActRig()
        rig.fake.trustedApps = [:]
        let outcome = rig.answer(try launchAct(rig))
        #expect(outcome.status == .failed && outcome.reason == .unsupported && rig.fake.opens.isEmpty)
    }

    @Test func aStopDuringTheLaunchWaitIsUnverifiable() throws {
        let rig = ActRig()
        let latch = rig.latch
        rig.fake.hooks["sleep"] = { latch.trigger(reason: .manual) }
        let outcome = rig.answer(try launchAct(rig))
        #expect(outcome.status == .unverifiable && rig.fake.opens.count == 1)
    }

    // MARK: security review LOWs (F049 delta)

    @Test func insertRefusesANonTextRoleEvenWhenSettable() throws {
        let rig = ActRig()
        rig.fake.focus = .element(node(1), owner: ActRig.pid)  // an AXButton with a settable selection
        rig.fake.settable = [1]
        rig.fake.ranges[1] = (0, 0)
        rig.fake.values[1] = "Send"
        let outcome = rig.answer(
            try rig.act(Self.insert, target: "fp_000000000000000a", focusFp: "fp_000000000000000a"))
        #expect(outcome.status == .failed && outcome.reason == .unsupported)  // mutant M26
        #expect(rig.fake.writes.isEmpty && rig.sink.attempts == 0)
    }

    @Test func aTimedOutWriteIsUnverifiableNotAxError() throws {
        // F058 R4 (intentional change): an erroring write is read back first; these read back unchanged.
        let rig = ActRig()
        rig.fake.writeResult = .timedOut
        rig.fake.lyingSet = true
        let outcome = rig.answer(try rig.act(Self.insert, target: Self.target))
        #expect(outcome.status == .unverifiable && outcome.reason == nil)  // it may have happened
        let failed = ActRig()
        failed.fake.writeResult = .failed
        failed.fake.lyingSet = true
        #expect(failed.answer(try failed.act(Self.insert, target: Self.target)).reason == .axError)
    }

    @Test func aFailedKeyDownStillLeavesTheLedgerEmpty() throws {
        let rig = ActRig()
        rig.sink.fail(.init(.key(45), down: true))
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .failed && outcome.reason == .axError)
        #expect(rig.ledger.held.isEmpty)  // I5: the failed down got its up too
    }

    @Test func aSleepAfterTheLadderStopsBeforeAnyEffect() throws {
        let rig = ActRig()
        let cont = rig.gapContinuous
        _ = rig.sleepGap
        rig.fake.hooks["focus"] = { cont.withLock { $0 += 600_000_000 } }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+t")))
        #expect(outcome.status == .refused && outcome.reason == .stopped)
        #expect(rig.sink.attempts == 0 && rig.slept == 1)
        let insert = ActRig()
        let insertCont = insert.gapContinuous
        _ = insert.sleepGap
        insert.fake.hooks["settable"] = { insertCont.withLock { $0 += 600_000_000 } }
        #expect(insert.answer(try insert.act(Self.insert, target: Self.target)).reason == .stopped)
        #expect(insert.fake.writes.isEmpty)
    }

    @Test func secureInputTurnedOnMidComboStopsTheKeyDown() throws {
        let rig = ActRig()
        let fake = rig.fake
        rig.between = { step in
            if step == 1 { fake.lock.withLock { fake.secureInput = true } }
        }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .refused && outcome.reason == .secureField)
        #expect(!rig.sink.events.contains { $0.input == .key(45) } && rig.ledger.held.isEmpty)
    }

    @Test func secureInputBeforeTheWriteStopsIt() throws {
        let rig = ActRig()
        let fake = rig.fake
        rig.fake.hooks["settable"] = { fake.lock.withLock { fake.secureInput = true } }
        let outcome = rig.answer(try rig.act(Self.insert, target: Self.target))
        #expect(outcome.status == .refused && outcome.reason == .secureField)
        #expect(rig.fake.writes.isEmpty)
    }

    @Test func theLedgerRefusesDownsOnceLiveEnded() {
        let rig = ActRig()
        _ = rig.arming.end()
        #expect(rig.ledger.down(.modifier(.command), pid: ActRig.pid, agent: "agt_x") == .sealed)
        #expect(rig.sink.attempts == 0)
    }

    @Test func aLayoutSwitchAfterTheLadderIsUnsupported() throws {
        let rig = ActRig()
        let layout = rig.fake.layout
        let fake = rig.fake
        rig.fake.hooks["focus"] = {
            if fake.calls.filter({ $0 == "focus" }).count == 2 { layout.switchTo(TestLayouts.azerty) }
        }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+a")))
        #expect(outcome.status == .failed && outcome.reason == .unsupported)  // cmd+a would now be cmd+q
        #expect(rig.sink.attempts == 0)
    }

    // MARK: the effect gate (evaluator MEDIUM 2)

    enum Landing: String, CaseIterable {
        case stop, disarm, expiry
    }

    /// Runs `landing` inside the `n`th read named `name` (a stop, a disarm, or the clock past the expiry).
    func land(_ landing: Landing, on name: String, nth: Int, in rig: ActRig) {
        let fake = rig.fake
        let latch = rig.latch
        let arming = rig.arming
        rig.fake.hooks[name] = {
            guard fake.calls.filter({ $0 == name }).count == nth else { return }
            switch landing {
            case .stop: latch.trigger(reason: .doubleEsc)
            case .disarm: _ = arming.end()
            case .expiry: fake.lock.withLock { fake.now += 3_000_000_000 }
            }
        }
    }

    static let expected: [Landing: ActReason] = [.stop: .stopped, .disarm: .notArmed, .expiry: .expired]

    @Test(arguments: Landing.allCases, ["trusted", "isRunning"])
    func aLandingBeforeTheOpenOpensNothing(_ landing: Landing, _ read: String) throws {
        let rig = ActRig()
        land(landing, on: read, nth: 1, in: rig)
        let outcome = rig.answer(try launchAct(rig))
        #expect(outcome.status == .refused && outcome.reason == Self.expected[landing])  // gate removed: red
        #expect(rig.fake.opens.isEmpty)
    }

    /// The ladder reads focus and Secure Event Input once each; the executor's reads are the second ones.
    @Test(arguments: Landing.allCases, ["focus", "secure"])
    func aLandingBeforeTheWriteWritesNothing(_ landing: Landing, _ read: String) throws {
        let rig = ActRig()
        land(landing, on: read, nth: 2, in: rig)
        let outcome = rig.answer(try rig.act(Self.insert, target: Self.target))
        #expect(outcome.status == .refused && outcome.reason == Self.expected[landing])  // mutant M38
        #expect(rig.fake.writes.isEmpty)
    }

    @Test func aMissingSelectionRangeIsUnsupported() throws {
        let rig = ActRig()
        rig.fake.ranges[3] = nil
        let outcome = rig.answer(try rig.act(Self.insert, target: Self.target))
        #expect(outcome.status == .failed && outcome.reason == .unsupported)  // mutant M40b
        #expect(rig.fake.writes.isEmpty)
    }

    @Test func aSignatureCheckPastItsBudgetTimesOutAndOpensNothing() throws {
        let rig = ActRig()
        rig.fake.trustTimesOut = true
        let outcome = rig.answer(try launchAct(rig))
        #expect(outcome.status == .failed && outcome.reason == .timeout)  // mutant M53
        #expect(rig.fake.opens.isEmpty)
    }

    @Test func theBudgetCutsASlowCheck() {
        #expect(
            Budget.run(ms: 30) {
                Thread.sleep(forTimeInterval: 0.3)
                return 1
            } == nil)
        #expect(Budget.run(ms: 500) { 7 } == 7)
    }

    // MARK: everything else

    @Test(arguments: [ActArgs.set(text: "x"), .pick(item: "Red")])  // F058: insert at end is supported now
    func otherOpsPassTheLadderThenAreUnsupported(_ args: ActArgs) throws {
        let rig = ActRig()
        let outcome = rig.answer(try rig.act(args, target: Self.target))
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(rig.fake.writes.isEmpty && rig.sink.attempts == 0 && rig.fake.opens.isEmpty)
    }
}
