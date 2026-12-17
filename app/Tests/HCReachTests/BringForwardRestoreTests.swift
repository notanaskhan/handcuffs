import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F052 test step 3, "home app restored in every path including errors", and "don't fight the user"
/// (contract, Rev 2 items 2 and 4). Every test asserts the final frontmost app.
extension HCReachTests {
    @Test func aDeniedActivationRestoresNothingAndDoesNotSettle() {
        let s = Scenario()
        s.activator.ladder[Scenario.target] = .denied
        let report = s.run()
        #expect(report.outcome == .failed(.activationDenied))
        #expect(report.span.rung == .denied && report.span.focusChange)
        #expect(report.span.restore == .notNeeded && report.span.returnUs == 0)
        #expect(report.span.settleUs == 0)
        #expect(s.activator.activateCalls == [.activate(Scenario.target, from: Scenario.home)])
        #expect(s.front == Scenario.home)
    }

    @Test func aTargetThatQuitsMidWaitFailsAndHomeIsRestored() {
        let s = Scenario()
        s.timeline.at(.milliseconds(60)) { [workspace = s.workspace] in workspace.apps = [] }
        let report = s.run()
        #expect(report.outcome == .failed(.targetQuit))
        #expect(report.span.restore == .restored)
        #expect(s.front == Scenario.home)
    }

    @Test func aStopMidWaitRestoresHomeAndNeverActivatesTheTargetAgain() {
        let s = Scenario()
        s.timeline.at(.milliseconds(60)) { [unowned s] in s.stopped = true }
        let report = s.run()
        #expect(report.outcome == .refused(.stopped))
        #expect(report.span.restore == .restored && report.span.returnUs == 65_000)
        #expect(s.activations(of: Scenario.target) == 1)
        #expect(s.activations(of: Scenario.home) == 1)
        #expect(s.front == Scenario.home)
    }

    @Test func abortMidWaitRestoresOnceAndTheLoopEnds() {
        let s = Scenario()
        s.timeline.at(.milliseconds(60)) { [unowned s] in s.engine.abort() }
        let report = s.run()
        #expect(report.outcome == .refused(.stopped))
        #expect(report.span.restore == .restored)
        #expect(s.activations(of: Scenario.home) == 1)
        #expect(s.activations(of: Scenario.target) == 1)
        #expect(s.front == Scenario.home)
        #expect(!s.engine.inProgress)
    }

    @Test func abortDuringTheActivateCallWithALateLanding() {
        let s = Scenario()
        s.activator.onActivate = { [unowned s] pid in
            if pid == Scenario.target { s.engine.abort() }
        }
        let report = s.run()
        #expect(report.outcome == .refused(.stopped))
        // abort's restore found home in front (not restored after the call returned); the landing at 20 ms
        // came during its settle and home was re-activated once; the engine's own restore then found home.
        #expect(s.activations(of: Scenario.target) == 1)
        #expect(s.activations(of: Scenario.home) == 1)
        #expect(s.front == Scenario.home)
        #expect(report.span.restore == .notNeeded)
    }

    @Test func aLateLandingAfterTheTimeoutIsUndoneOnce() {
        let s = Scenario()
        s.activator.landing = [Scenario.target: .milliseconds(340), Scenario.home: .milliseconds(30)]
        let report = s.run()
        #expect(report.outcome == .timedOut)
        #expect(report.span.targetFrontUs == nil)
        #expect(report.span.restore == .notNeeded && report.span.returnUs == 0)
        #expect(s.activations(of: Scenario.home) == 1)
        #expect(s.front == Scenario.home)
    }

    @Test func aHomeThatNeverComesBackFailsAfterTheBudget() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        s.activator.landing[Scenario.home] = nil
        let report = s.run()
        #expect(report.outcome == .failed(.homeNotRestored))
        #expect(report.span.restore == .failed)
        #expect(report.span.returnUs == 200_000)
        #expect(s.front == Scenario.target)
    }

    @Test func aHomeThatQuitIsNotActivated() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        s.timeline.at(.milliseconds(60)) { [activator = s.activator] in activator.apps[Scenario.home] = nil }
        let report = s.run()
        #expect(report.outcome == .ok)
        #expect(report.span.restore == .homeGone && report.span.returnUs == 0)
        #expect(s.activations(of: Scenario.home) == 0)
    }

    @Test func theUserSwitchingToAThirdAppIsNeverUndone() {
        let s = Scenario()
        s.activator.landing = [Scenario.home: .milliseconds(65), Scenario.safari: .milliseconds(10)]
        s.activator.schedule(front: Scenario.safari, at: .milliseconds(80))
        s.activator.schedule(front: Scenario.target, at: .milliseconds(110))  // the request lands late
        let report = s.run()
        #expect(report.outcome == .refused(.userSwitched))
        #expect(report.span.restore == .userMovedOn && report.span.returnUs == 0)
        #expect(s.activations(of: Scenario.home) == 0)
        // The target popped up in settle: the user's choice (Safari) is re-activated once, never home.
        #expect(s.activator.activateCalls.last == .activate(Scenario.safari, from: Scenario.target))
        #expect(s.activations(of: Scenario.safari) == 1)
        #expect(s.front == Scenario.safari)
    }

    @Test func theUserSwitchingDuringTheReturnStopsTheRestore() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        s.activator.landing[Scenario.home] = nil
        s.activator.schedule(front: Scenario.safari, at: .milliseconds(170))
        let report = s.run()
        #expect(report.outcome == .ok)
        #expect(report.span.restore == .userMovedOn)
        #expect(report.span.returnUs == 25_000)
        #expect(s.front == Scenario.safari)
    }

    @Test func transientFrontmostAppsAreNotTheUser() {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        s.activator.landing[Scenario.target] = nil
        s.activator.schedule(front: Scenario.accessory, at: .milliseconds(40))
        s.activator.schedule(front: 9_999, at: .milliseconds(60))  // no facts: unknown
        s.activator.apps[Scenario.safari]?.terminated = true
        s.activator.schedule(front: Scenario.safari, at: .milliseconds(80))  // terminated: unknown
        let report = s.run()
        #expect(report.outcome == .ok)
        #expect(report.span.reachUs == 145_000)
        // Security review LOW: the target was never seen in front and the frontmost app is not a regular
        // app (terminated Safari), so home is not forced over it.
        #expect(report.span.restore == .leftAlone)
        #expect(report.span.returnUs == 0)
        #expect(s.activations(of: Scenario.home) == 0)
    }

    /// Evaluator LOW: the restore step's own `.other` branch (not the wait's): a third app is in front when a
    /// stop or an abort arrives.
    @Test func aThirdAppInFrontAtAStopOrAbortIsLeftAlone() {
        let stop = Scenario()
        stop.timeline.at(.milliseconds(60)) { [unowned stop] in
            stop.activator.schedule(front: Scenario.safari, at: .milliseconds(60))
            stop.stopped = true
        }
        let stopped = stop.run()
        #expect(stopped.outcome == .refused(.stopped))
        #expect(stopped.span.restore == .userMovedOn && stopped.span.returnUs == 0)
        #expect(stop.activations(of: Scenario.home) == 0)
        #expect(stop.front == Scenario.safari)
        let abort = Scenario()
        abort.timeline.at(.milliseconds(60)) { [unowned abort] in
            abort.activator.schedule(front: Scenario.safari, at: .milliseconds(60))
            abort.engine.abort()
        }
        let aborted = abort.run()
        #expect(aborted.outcome == .refused(.stopped))
        #expect(aborted.span.restore == .userMovedOn)
        #expect(abort.activations(of: Scenario.home) == 0)
        #expect(abort.front == Scenario.safari)
    }

    @Test func aNonRegularFrontmostIsLeftAloneUnlessTheTargetWasSeen() {
        let never = Scenario()
        never.reachable(at: .milliseconds(145))
        never.activator.landing[Scenario.target] = nil
        // A Spotlight-like panel comes to the front.
        never.activator.schedule(front: Scenario.accessory, at: .milliseconds(100))
        let left = never.run()
        #expect(left.outcome == .ok && left.span.restore == .leftAlone)
        #expect(never.activations(of: Scenario.home) == 0)
        #expect(never.front == Scenario.accessory)
        let seen = Scenario()
        seen.reachable(at: .milliseconds(145))
        // The panel comes after the target was in front (20 ms).
        seen.activator.schedule(front: Scenario.accessory, at: .milliseconds(100))
        let restored = seen.run()
        #expect(restored.span.restore == .restored)
        #expect(seen.activations(of: Scenario.home) == 1)
    }

    @Test func anUnknownReadIsRetriedOnceBeforeRestoring() {
        // Never seen in front during the wait; at restore the first read fails and the retry sees the target.
        // (The first scripted read is taken by the wait's last poll at 300 ms.)
        let retry = Scenario()
        retry.activator.landing[Scenario.target] = nil
        retry.timeline.at(.milliseconds(300)) { [activator = retry.activator] in
            activator.nextReads = [Scenario.home, nil, Scenario.target]
        }
        let report = retry.run()
        #expect(report.span.restore == .restored)
        #expect(retry.activations(of: Scenario.home) == 1)
        // Two failed reads and the target never seen: nothing is activated.
        let blind = Scenario()
        blind.activator.landing[Scenario.target] = nil
        blind.timeline.at(.milliseconds(300)) { [activator = blind.activator] in
            activator.nextReads = [Scenario.home, nil, nil]
        }
        let left = blind.run()
        #expect(left.span.restore == .leftAlone)
        #expect(blind.activations(of: Scenario.home) == 0)
        // Two failed reads but the target was seen in front: home is put back.
        let seen = Scenario()
        seen.timeline.at(.milliseconds(300)) { [activator = seen.activator] in
            activator.nextReads = [Scenario.home, nil, nil]
        }
        #expect(seen.run().span.restore == .restored)
        #expect(seen.activations(of: Scenario.home) == 1)
    }
}
