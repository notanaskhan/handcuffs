import Foundation
import HCAccess
import HCProtocol

/// F057 (docs/sprints/F057.md § 2 and § 14, ADR 0040): `press` on the target ladder row 14 re-verified, and only
/// that node. Pre-press checks on a fresh snapshot S0 (P1–P8, a stop or disarm winning over each), the press
/// timeout, Live and the effect gate, then exactly one AXPress (never retried, never a coordinate click, a key
/// or a mouse event), the timeout set back, and the read-back: S1 at once, S2 at 8 ms, S3 at 55 ms after the
/// press. Any change against S0 is `verified`; a `success` press with three complete unchanged snapshots is
/// `failed/no_effect`; everything else is `unverifiable`. The AX return code alone never verifies.
struct ActPress {
    static let pressRoles: Set<String> = [
        "AXButton", "AXCheckBox", "AXRadioButton", "AXLink", "AXDisclosureTriangle",
    ]
    /// web-act: a tap on a text field takes keyboard focus (FocusFirst.tap) instead of failing `unsupported`.
    static let focusRoles: Set<String> = ["AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"]
    /// Window controls are never pressed (coordinator decision, Rev 2 § 14.6).
    static let windowControls: Set<String> = [
        "AXCloseButton", "AXFullScreenButton", "AXZoomButton", "AXMinimizeButton",
    ]
    static let action = "AXPress"
    static let pressTimeoutS = 0.5
    static let settleMs = 8
    static let finalSettleMs = 55

    typealias Outcome = ActExecutor.Outcome

    let executor: ActExecutor

    private var checks: ActChecks { executor.checks }
    private var world: ActWorld { executor.world }

    func run(_ passed: ActChecks.Passed) -> Outcome {
        let io = world.press
        guard io.available, let target = passed.target, let pid = passed.pid else {
            return early(.unsupported, failed: true, passed)
        }
        guard let walkedRole = passed.targetRole else { return early(.unsupported, failed: true, passed) }
        guard io.ownerPID(target) == pid else { return early(.wrongApp, failed: false, passed) }
        let stop: () -> Bool = { checks.held(for: passed) != nil }
        let before = io.snapshot(target, pid, true, stop)
        if Self.focusRoles.contains(walkedRole) {
            if let (reason, failed) = Self.judgeTarget(
                before, walkedRole: walkedRole, walkedLabel: passed.targetLabel)
            {
                return early(reason, failed: failed, passed)
            }
            guard before.enabled == .value(.bool(true)) else {
                return early(.unsupported, failed: true, passed)
            }
            var done = FocusFirst(executor: executor).tap(passed)
            if done.status != .refused { done.via = .focus }  // pointer-click (v1.13): the rung that acted
            return done
        }
        // pointer-click (ADR 0071): every target that passes the checks takes the click ladder (ClickLadder);
        // a rung that did nothing goes on to the next, the last is the real pointer.
        if let (reason, failed) = Self.pointerJudge(
            before, walkedRole: walkedRole, walkedLabel: passed.targetLabel)
        {
            return early(reason, failed: failed, passed)
        }
        // Engine R3 item 4 (plan § 2, § 10.5): AXPress on web content returns success and often does nothing
        // (Chrome, basic mode: 8 of 8), so web content never takes the AX rungs: the real pointer only.
        if passed.targetInWeb { return pointer(passed, before) }
        var ladder = ClickLadder(
            io: io, target: target, pid: pid, walkedRole: walkedRole, walkedLabel: passed.targetLabel,
            before: before, stop: stop)
        while let rung = ladder.next() {
            switch rung {
            case .select(let row, _):
                return SelectRow(executor: executor).run(row, passed)
            case .act(let node, let action, let via, let shot):
                if let done = act(node, action, via, shot, pid: pid, passed) { return done }
            }
        }
        return pointer(passed, before)
    }

    /// One rung's AX action behind the effect gate; nil when it did nothing (unsupported: the next rung).
    private func act(
        _ node: AXNode, _ action: AXActName, _ via: ClickVia, _ shot: ReadBack.Snapshot, pid: Int32,
        _ passed: ActChecks.Passed
    ) -> Outcome? {
        let io = world.press
        io.setTimeout(node, Self.pressTimeoutS)
        if let refusal = checks.held(for: passed) { return .refused(refusal) }
        let start = world.nowNs()
        if let refusal = executor.gate(passed) { return .refused(refusal) }
        let code = io.press(node, action)
        io.setTimeout(node, WalkLimits.defaultCallTimeout)
        let pressed = world.nowNs()
        let act = ActExecutor.micros(pressed - start)
        var done: Outcome
        switch code {
        case .actionUnsupported, .notImplemented: return nil  // nothing acted: the next rung
        // F061 D9: gone after a press call that may have landed: never "nothing happened" (no auto re-plan).
        case .invalidElement: done = Outcome(status: .unverifiable, reason: nil, actUs: act)
        case .other: done = Outcome(status: .failed, reason: .axError, actUs: act)
        case .success, .cannotComplete:
            // pointer-click security pass HIGH: an action that may have landed is never followed by another rung
            // (an async Send or Pay would fire twice on one decision); `no_effect` goes back to be re-planned
            done = readBack(code, node, pid: pid, before: shot, pressed: pressed, act: act, passed)
        }
        done.via = via
        return done
    }

    /// pointer-click (ADR 0071): the real-pointer click, or `failed/unsupported` when it can't run.
    private func pointer(_ passed: ActChecks.Passed, _ before: ReadBack.Snapshot) -> Outcome {
        guard var done = PointerClick(executor: executor).run(passed, before: before) else {
            return early(.unsupported, failed: true, passed)
        }
        if done.status != .refused { done.via = .pointer }
        return done
    }

    /// P4–P8 on S0 (§ 2.2, § 14.1, § 14.6, security LOW-2/LOW-3): gone → stale; role unreadable → ax_error;
    /// role changed → stale; subrole unreadable or secure → secure_field; enabled, actions, label reads,
    /// identifier or parent hints unreadable → ax_error; label changed since the walk → stale; window control
    /// (subrole, identifier, title-bar parent), disabled, or no AXPress → unsupported. Returns the reason and
    /// whether it is a failure (else a refusal).
    static func judge(_ shot: ReadBack.Snapshot, walkedRole: String, walkedLabel: String?) -> (
        ActReason, Bool
    )? {
        if let found = pointerJudge(shot, walkedRole: walkedRole, walkedLabel: walkedLabel) { return found }
        return offersPress(shot) ? nil : (.unsupported, true)
    }

    /// `judge` without the AXPress check: what a pointer-click target must also pass (ADR 0071).
    static func pointerJudge(_ shot: ReadBack.Snapshot, walkedRole: String, walkedLabel: String?) -> (
        ActReason, Bool
    )? {
        if let found = judgeTarget(shot, walkedRole: walkedRole, walkedLabel: walkedLabel) { return found }
        let subrole: String? = if case .value(let text) = shot.subrole { text } else { nil }
        // § 14.6 and LOW-3: window controls by subrole, identifier, or a title-bar parent.
        if let subrole, windowControls.contains(subrole) { return (.unsupported, true) }
        if ReadBack.isWindowControl(shot) { return (.unsupported, true) }
        // pointer-click ladder: text, images, groups, rows and cells often carry no AXEnabled at all; a control
        // must say enabled, and anything that says disabled is never clicked.
        let noFlagOK =
            shot.enabled == .missing && !Self.pressRoles.contains(walkedRole)
            && !ClickLadder.menuRoles.contains(walkedRole) && walkedRole != "AXMenuItem"
        guard shot.enabled == .value(.bool(true)) || noFlagOK else { return (.unsupported, true) }
        return nil
    }

    static func offersPress(_ shot: ReadBack.Snapshot) -> Bool {
        if case .value(let names) = shot.actions, names.contains(Self.action) { return true }
        return false
    }

    /// The checks every tap target gets (a press or web-act's focus tap): gone → stale; role unreadable →
    /// ax_error; role changed → stale; subrole unreadable or secure → secure_field; enabled, actions, label
    /// reads, identifier or parent hints unreadable → ax_error; label changed since the walk → stale.
    static func judgeTarget(_ shot: ReadBack.Snapshot, walkedRole: String, walkedLabel: String?) -> (
        ActReason, Bool
    )? {
        if shot.targetGone { return (.stale, false) }
        if shot.role.isUnknown { return (.axError, true) }
        guard case .value(let role) = shot.role, ActChecks.same(role, walkedRole) else {
            return (.stale, false)
        }
        let subrole: String?
        switch shot.subrole {
        case .unknown: return (.secureField, false)  // fail closed, before any other core read counts
        case .missing: subrole = nil
        case .value(let text): subrole = text
        }
        if SecureGuard.isSecure(role: role, subrole: subrole) { return (.secureField, false) }
        let core = [
            shot.enabled.isUnknown, shot.actions.isUnknown, shot.title.isUnknown, shot.description.isUnknown,
            shot.help.isUnknown, shot.identifier.isUnknown, shot.parentSubrole.isUnknown,
            shot.parentIdentifier.isUnknown,
        ]
        if core.contains(true) { return (.axError, true) }
        // LOW-2: relabelled since the walk (e.g. Cancel -> Delete): the gate judged another control.
        if !ReadBack.sameLabel(walked: walkedLabel, now: ReadBack.label(shot)) { return (.stale, false) }
        return nil
    }

    /// Before the press a stop or disarm that landed meanwhile wins over the row's own answer (§ 14.2).
    private func early(_ reason: ActReason, failed: Bool, _ passed: ActChecks.Passed) -> Outcome {
        if let refusal = checks.held(for: passed) { return .refused(refusal) }
        return failed ? .failed(reason) : .refused(reason)
    }

    private func readBack(
        _ code: PressCode, _ target: AXNode, pid: Int32, before: ReadBack.Snapshot, pressed: Int64,
        act: Int64,
        _ passed: ActChecks.Passed
    ) -> Outcome {
        let io = world.press
        let stop: () -> Bool = { checks.held(for: passed) != nil }
        let unverifiable = {
            Outcome(status: .unverifiable, reason: nil, actUs: act, verifyUs: self.since(pressed))
        }
        var complete = true
        for at in [0, Self.settleMs, Self.finalSettleMs] {
            if stop() { return unverifiable() }
            let wait = Int64(at) * 1_000_000 - (world.nowNs() - pressed)
            if wait > 0 { world.sleepMs(Int((wait + 999_999) / 1_000_000)) }
            if stop() { return unverifiable() }
            let after = io.snapshot(target, pid, false, stop)
            if stop() { return unverifiable() }
            switch ReadBack.compare(before, after, target: target) {
            case .changed:
                return Outcome(status: .verified, reason: nil, actUs: act, verifyUs: since(pressed))
            case .same(let whole): complete = complete && whole
            }
        }
        guard code == .success, complete else { return unverifiable() }
        return Outcome(status: .failed, reason: .noEffect, actUs: act, verifyUs: since(pressed))
    }

    private func since(_ start: Int64) -> Int64 { ActExecutor.micros(since: start, world) }
}
