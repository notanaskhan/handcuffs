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

    /// Rev 7 (live HIGH): we called activate and it was accepted, so we own the focus change. A frontmost app
    /// that is not the user's choice (unknown, terminated, accessory) never stops the restore.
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
        #expect(report.span.restore == .restored)
        #expect(s.activations(of: Scenario.home) == 1)
        #expect(s.front == Scenario.home)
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

    @Test func aNonRegularFrontmostDoesNotBlockTheRestore() {
        for landing: Duration? in [nil, .milliseconds(20)] {
            let s = Scenario()
            s.reachable(at: .milliseconds(145))
            s.activator.landing[Scenario.target] = landing
            // A Spotlight-like panel comes to the front.
            s.activator.schedule(front: Scenario.accessory, at: .milliseconds(100))
            let report = s.run()
            #expect(report.outcome == .ok && report.span.restore == .restored)
            #expect(s.activations(of: Scenario.home) == 1)
            #expect(s.front == Scenario.home)
        }
    }

    /// Rev 7, the live failure: every frontmost read unknown (per-app and system-wide), the target really came
    /// forward and never became reachable. Home must still be put back.
    @Test func everyFrontmostReadUnknownStillRestoresHome() {
        let s = Scenario()
        s.activator.onActivate = { [activator = s.activator] pid in
            if pid == Scenario.target {
                activator.systemWideUnknown = true
                activator.perAppUnknown = true
            }
        }
        let report = s.run()
        #expect(report.span.targetFrontUs == nil)
        #expect(s.activations(of: Scenario.home) == 1)
        #expect(s.front == Scenario.home)
        // The restore couldn't be confirmed, so it is reported as not restored (never as "left alone").
        #expect(report.span.restore == .failed)
        #expect(report.outcome == .failed(.homeNotRestored))
    }

    /// `leftAlone` is only for a denied activation: nothing was requested, so we don't own the focus.
    @Test func leftAloneOnlyWhenTheActivationWasDenied() {
        let denied = Scenario()
        denied.activator.ladder[Scenario.target] = .denied
        denied.activator.onActivate = { [activator = denied.activator] _ in
            activator.systemWideUnknown = true
            activator.perAppUnknown = true
        }
        let report = denied.run()
        #expect(report.outcome == .failed(.activationDenied))
        #expect(report.span.restore == .leftAlone)
        #expect(denied.activations(of: Scenario.home) == 0)
    }

    @Test func anUnknownSystemWideReadFallsBackAndIsRetriedOnce() {
        // Per-app reads fail, so the system-wide read decides; its first answer at restore is unknown and the
        // retry sees the target. (The first scripted read is taken by the wait's last poll at 300 ms.)
        let retry = Scenario()
        retry.activator.perAppUnknown = true
        retry.activator.landing[Scenario.target] = nil
        retry.timeline.at(.milliseconds(300)) { [activator = retry.activator] in
            activator.nextReads = [Scenario.home, nil, Scenario.target]
        }
        #expect(retry.run().span.restore == .restored)
        #expect(retry.activations(of: Scenario.home) == 1)
        // Two unknown reads after an accepted activation: home is put back anyway.
        let blind = Scenario()
        blind.activator.perAppUnknown = true
        blind.activator.landing[Scenario.target] = nil
        blind.timeline.at(.milliseconds(300)) { [activator = blind.activator] in
            activator.nextReads = [Scenario.home, nil, nil]
        }
        #expect(blind.run().span.restore == .restored)
        #expect(blind.activations(of: Scenario.home) == 1)
    }

    /// Rev 7: the per-app `AXFrontmost` reads are the first source, so a system-wide read that is unknown
    /// throughout (the live run) changes nothing.
    @Test func perAppReadsCarryTheRunWhenTheSystemWideReadFails() {
        let s = Scenario()
        s.activator.onActivate = { [activator = s.activator] _ in activator.systemWideUnknown = true }
        s.reachable(at: .milliseconds(145))
        let report = s.run()
        #expect(report.outcome == .ok)
        #expect(report.span.targetFrontUs == 20_000)
        #expect(report.span.returnUs == 65_000 && report.span.restore == .restored)
        #expect(s.front == Scenario.home)
    }

    /// Neither app says it's frontmost: the system-wide read names the third app. If it can't, that is not
    /// proof the user moved on, so the wait goes on and home is restored at the end.
    @Test func neitherAppFrontmostAsksTheSystemWideRead() {
        let named = Scenario()
        named.activator.landing[Scenario.target] = nil
        named.activator.schedule(front: Scenario.safari, at: .milliseconds(80))
        #expect(named.run().outcome == .refused(.userSwitched))
        #expect(named.activations(of: Scenario.home) == 0)
        let unnamed = Scenario()
        unnamed.activator.onActivate = { [activator = unnamed.activator] _ in
            activator.systemWideUnknown = true
        }
        unnamed.activator.landing = [Scenario.home: .milliseconds(65)]
        unnamed.activator.schedule(front: Scenario.safari, at: .milliseconds(80))
        let report = unnamed.run()
        #expect(report.outcome == .timedOut)
        #expect(unnamed.activations(of: Scenario.home) == 1)
        #expect(unnamed.front == Scenario.home)
    }
}
