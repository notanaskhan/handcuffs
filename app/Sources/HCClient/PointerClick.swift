import Foundation
import HCAccess
import HCInput
import HCProtocol

/// pointer-click (ADR 0071; human 2026-12-23 "move cursor, click around"): the real-pointer fallback for a gated
/// `tap` whose target has no usable AX press (a role AXPress doesn't serve, no AXPress action, the press call
/// unsupported, or a press with no effect). Same act, same ticket, same gate decision: nothing here widens what
/// the gate allowed. `ActPress` calls it only after its own target checks on S0 (not gone, same role and label,
/// not secure, not a window control, enabled).
///
/// Before anything is posted, each answering `failed/unsupported` (nothing done) when it fails:
/// the pointer seam exists · the app is the frontmost app (the brain brings it forward first through its gated
/// `bring_forward`, hc.session.input_front) · a visible click point from the AX frame clipped to its window and
/// screen (`PointerAim.point`) · the window under that point is the app's own (`PointerAim.clear`) · the AX
/// hit-test there is the target or within the same control (`PointerAim.related`).
/// Then, right before the down: the latch, Live and the task fence · Secure Event Input (`secure_field`) · the
/// user's hands: no key or button physically down and no mouse movement for `quietMs` (waits up to `waitMs`,
/// else `busy`: never fight the user) · the app still frontmost (`wrong_app`) · the effect gate (latch, Live,
/// sleep gap, expiry). One left down and one up at the point through the `HeldLedger` (recorded and journaled
/// before posting, so a stop releases the button), the user's pointer put back where it was unless the user
/// moved it meanwhile, then the re-observe: the target, the app's focus or its windows changed → `verified`,
/// else `unverifiable` (a click may act without a visible change; never "nothing happened").
struct PointerClick {
    typealias Outcome = ActExecutor.Outcome

    static let quietMs = 300
    static let waitMs = 600
    static let pollMs = 20
    static let holdMs = 12
    /// The re-observe samples, in ms after the up (a web page needs longer than a native control).
    static let samplesMs = [0, 40, 150, 400]

    /// Never clicked by pointer: whole windows and containers (their centre is anyone's), and controls whose
    /// click sets a value by position (a slider, a scroll bar, a splitter) instead of pressing something.
    static let neverRoles: Set<String> = [
        "AXWindow", "AXApplication", "AXSheet", "AXDrawer", "AXWebArea", "AXScrollArea", "AXSplitGroup",
        "AXMenuBar", "AXScrollBar", "AXSlider", "AXIncrementor", "AXValueIndicator", "AXSplitter",
        "AXSecureTextField", "AXLayoutArea", "AXBrowser",
        // security pass HIGH: lists, tables and bars hold many controls; their centre is any one of them
        "AXList", "AXTable", "AXOutline", "AXGrid", "AXToolbar", "AXTabGroup", "AXRadioGroup",
    ]

    let executor: ActExecutor
    private var checks: ActChecks { executor.checks }
    private var world: ActWorld { executor.world }

    /// Nil when the fallback can't run (the caller answers `failed/unsupported`); else the click's outcome.
    func run(_ passed: ActChecks.Passed, before: ReadBack.Snapshot) -> Outcome? {
        let io = world.pointer
        guard io.available, let target = passed.target, let pid = passed.pid, let role = passed.targetRole,
            !Self.neverRoles.contains(role)
        else { return nil }
        guard world.frontmostPID() == pid, let point = aim(target, pid: pid) else { return nil }
        return click(at: point, target: target, pid: pid, before: before, passed)
    }

    /// The click point, only while the window on top there is the app's and the hit-test is the target.
    private func aim(_ target: AXNode, pid: Int32) -> InputPoint? {
        let io = world.pointer
        guard let frame = io.frame(target),
            let point = PointerAim.point(
                element: frame, window: io.windowFrame(target), displays: io.displays()),
            PointerAim.clear(at: point, pid: pid, windows: io.windowStack(), own: io.own),
            PointerAim.related(io.hit(pid, point), target, parent: io.parent, inert: io.inert)
        else { return nil }
        return point
    }

    private func click(
        at point: InputPoint, target: AXNode, pid: Int32, before: ReadBack.Snapshot,
        _ passed: ActChecks.Passed
    ) -> Outcome {
        let io = world.pointer
        if let refusal = checks.held(for: passed) { return .refused(refusal) }
        if world.secureInputOn() { return .refused(.secureField) }
        if let refusal = waitForQuietHands(passed) { return .refused(refusal) }
        guard world.frontmostPID() == pid else { return .refused(.wrongApp) }
        // security pass MEDIUM: the wait may have let a banner, card or reflow in: aim again, same point
        guard aim(target, pid: pid) == point else { return .refused(.stale) }
        let focusBefore = world.focus(pid)
        let boundsBefore = world.bounds(pid)
        let home = io.location()
        if let refusal = executor.gate(passed) { return .refused(refusal) }
        let start = world.nowNs()
        var stamp: Int64?
        let down = executor.ledger.down(
            .button(.left), pid: pid, agent: passed.agent, at: point, expecting: nil, started: &stamp)
        switch down {
        case .posted, .failed: break
        case .sealed: return .refused(.stopped)
        case .gone: return .refused(.unreachable)
        default: return .failed(.axError)
        }
        world.sleepMs(Self.holdMs)
        var up = executor.ledger.up(.button(.left), pid: pid, agent: passed.agent, expecting: stamp)
        if up == .failed {
            up = executor.ledger.up(.button(.left), pid: pid, agent: passed.agent, expecting: stamp)
        }
        let clicked = world.nowNs()
        let act = ActExecutor.micros(clicked - start)
        restore(home, from: point)
        if up == .failed || up == .invalid {
            executor.endLive()  // a button that may still be held: Live ends (as a key up that fails twice)
            return Outcome(status: .failed, reason: .axError, actUs: act)
        }
        if down == .failed { return Outcome(status: .failed, reason: .axError, actUs: act) }
        executor.note("tap.pointer \(passed.body.actionId)")
        return verify(
            target, pid: pid, before: before, focus: focusBefore, bounds: boundsBefore, clicked, act, passed)
    }

    /// No key or button held by the user and no mouse movement for `quietMs`; waits up to `waitMs`.
    private func waitForQuietHands(_ passed: ActChecks.Passed) -> ActReason? {
        var waited = 0
        while world.userInputDown() || world.pointer.msSinceUserMouse() < Self.quietMs {
            if waited >= Self.waitMs { return .busy }
            world.sleepMs(Self.pollMs)
            waited += Self.pollMs
            if let refusal = checks.held(for: passed) { return refusal }
        }
        if waited > 0, world.nowNs() > passed.body.expiresNs { return .expired }
        return nil
    }

    /// The user's pointer goes back where it was, unless the user moved it off the click point meanwhile.
    private func restore(_ home: InputPoint?, from point: InputPoint) {
        guard let home, home != point, let now = world.pointer.location() else { return }
        guard abs(now.x - point.x) <= 1, abs(now.y - point.y) <= 1 else { return }
        _ = world.pointer.warp(home)
    }

    private func verify(
        _ target: AXNode, pid: Int32, before: ReadBack.Snapshot, focus: ActWorld.Focus, bounds: [Rect],
        _ clicked: Int64, _ act: Int64, _ passed: ActChecks.Passed
    ) -> Outcome {
        let stop: () -> Bool = { checks.held(for: passed) != nil }
        let since = { ActExecutor.micros(since: clicked, world) }
        for at in Self.samplesMs {
            if stop() { break }
            let wait = Int64(at) * 1_000_000 - (world.nowNs() - clicked)
            if wait > 0 { world.sleepMs(Int((wait + 999_999) / 1_000_000)) }
            if stop() { break }
            if case .changed = ReadBack.compare(
                before, world.press.snapshot(target, pid, false, stop), target: target)
            {
                return Outcome(status: .verified, reason: nil, actUs: act, verifyUs: since())
            }
            if Self.moved(focus, world.focus(pid)) || world.bounds(pid) != bounds {
                return Outcome(status: .verified, reason: nil, actUs: act, verifyUs: since())
            }
        }
        return Outcome(status: .unverifiable, reason: nil, actUs: act, verifyUs: since())
    }

    static func moved(_ before: ActWorld.Focus, _ after: ActWorld.Focus) -> Bool {
        switch (before, after) {
        case (.none, .none): false
        case (.element(let a, let x), .element(let b, let y)): a != b || x != y
        case (.unreadable, _), (_, .unreadable): false
        default: true
        }
    }
}
