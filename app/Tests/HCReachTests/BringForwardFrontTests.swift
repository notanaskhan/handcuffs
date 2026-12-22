import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// front-ok (live 2026-12-22, "open YouTube in a new tab in Chrome" from Cursor: `refused_no_home`): with the
/// window backend, a home that can't be restored never refuses the bring-forward.
extension HCReachTests {
    /// Notes not showing yet (no window, Stage Manager off), the window comes at `at`.
    private static func arriving(front: Int32?, at: Duration = .milliseconds(400)) -> BringForwardScenario {
        let s = BringForwardScenario()
        s.workspace.stageManager = false
        s.workspace.windowsByPID[notesPID] = []
        s.windows = FakeWindowRepair()
        s.activator.schedule(front: front, at: .zero)
        s.reachable(at: at)
        return s
    }

    /// After an activating launch the target is already front: fixed in place, nothing activated, ok.
    @Test func aTargetAlreadyFrontAfterALaunchIsOK() {
        let s = Self.arriving(front: notesPID)
        let report = s.run(waitMs: 2000, hold: true)
        #expect(report.outcome == .ok && report.span.inPlace && report.hold == nil)
        #expect(s.activator.activateCalls.isEmpty)
    }

    /// Front with its window on stage: already reachable, nothing done at all.
    @Test func aTargetFrontWithItsWindowIsAlreadyReachable() {
        let s = Self.arriving(front: notesPID, at: .zero)
        s.timeline.apply()
        let report = s.run(waitMs: 2000, hold: true)
        #expect(report.outcome == .alreadyReachable)
        #expect(s.activator.activateCalls.isEmpty && s.windows?.calls == [])
    }

    /// The frontmost reads fail (mid launch, a Stage Manager swap): in place, nothing activated, ok when it lands.
    @Test func anUnknownFrontIsFixedInPlaceNotRefused() {
        let s = Self.arriving(front: notesPID)
        s.activator.systemWideUnknown = true
        s.activator.perAppUnknown = true
        let report = s.run(waitMs: 2000, hold: true)
        #expect(report.outcome == .ok && report.span.inPlace && report.hold == nil)
        #expect(s.activator.activateCalls.isEmpty)
    }

    /// A non-user app in front (a panel, a menu-bar app): the target is activated from it, with no hold.
    @Test func aNonUserAppInFrontActivatesWithoutAHold() {
        let s = Self.arriving(front: BringForwardScenario.accessory)
        let report = s.run(waitMs: 2000, hold: true)
        #expect(report.outcome == .ok && report.span.inPlace && report.hold == nil)
        #expect(s.activations(of: notesPID) == 1 && s.activations(of: BringForwardScenario.accessory) == 0)
        #expect(report.span.focusChange)
    }

    /// Our own app in front: never recorded as a home, the target comes forward from it.
    @Test func ourOwnAppInFrontIsNoHome() {
        let s = Self.arriving(front: BringForwardScenario.home)
        s.ownPIDs = [BringForwardScenario.home]
        let report = s.run(waitMs: 2000, hold: true)
        #expect(report.outcome == .ok && report.hold == nil && report.span.inPlace)
        #expect(s.activations(of: notesPID) == 1)
    }

    /// A stop before the in-place activation activates nothing.
    @Test func aStopBeforeTheInPlaceActivationActivatesNothing() {
        let s = Self.arriving(front: BringForwardScenario.accessory)
        s.activator.apps[notesPID]?.hidden = true
        s.windows?.effects[.unhide] = { [s] in s.stopped = true }
        #expect(s.run(waitMs: 2000, hold: true).outcome == .refused(.stopped))
        #expect(s.activator.activateCalls.isEmpty)
    }

    /// Security MEDIUM: a secure-input prompt in front (a password panel) is never activated over.
    @Test func aSecureInputPanelInFrontIsStillRefused() {
        let s = Self.arriving(front: BringForwardScenario.accessory)
        s.secureInput = true
        #expect(s.run(waitMs: 2000, hold: true).outcome == .refused(.noHome))
        #expect(s.activator.activateCalls.isEmpty)
    }

    /// Security MEDIUM: an unknown front never runs a step that activates (reopen, unhide).
    @Test func anUnknownFrontNeverReopensOrUnhides() {
        let s = Self.arriving(front: notesPID)
        s.activator.systemWideUnknown = true
        s.activator.perAppUnknown = true
        s.activator.apps[notesPID]?.hidden = true
        _ = s.run(waitMs: 2000, hold: true)
        #expect(s.windows?.calls == [] && s.activator.activateCalls.isEmpty)
    }

    /// Without the window backend (the manual tool), F052/F053 are unchanged: no home is still refused.
    @Test func withoutTheBackendNoHomeIsStillRefused() {
        let s = BringForwardScenario()
        s.activator.systemWideUnknown = true
        #expect(s.run().outcome == .refused(.noHome))
    }
}
