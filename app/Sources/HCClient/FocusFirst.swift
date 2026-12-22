import Foundation
import HCAccess
import HCProtocol

/// F060 focus-first (keystroke-typing, human 2026-12-22 "i want typing to work everywhere"): a put whose target
/// isn't focused yet (YouTube's search box before anything clicked it) used to be refused `focus_changed`. When
/// the ladder passed it with `focusFirst` (an editable, non-secure text row of the pid; the current focus
/// unchanged since judged), this runs the effect gate (latch, Live, task fence, the judged focus, Secure Event
/// Input, sleep gap, expiry), makes the one `kAXFocused = true` write on the target, then polls the focus for
/// at most `waitMs`. Only when the pid's focus is exactly the target does the insert or set run, on the typing
/// `Passed` the ladder makes (`ActChecks.refocused`), with every one of its own checks. Never a click, never a
/// key: a field that won't take focus is `failed/no_effect`.
struct FocusFirst {
    typealias Outcome = ActExecutor.Outcome

    static let waitMs = 300
    static let pollMs = 10

    let executor: ActExecutor
    private var checks: ActChecks { executor.checks }
    private var world: ActWorld { executor.world }

    func run(_ passed: ActChecks.Passed, then body: (ActChecks.Passed) -> Outcome) -> Outcome {
        guard passed.focusFirst else { return body(passed) }
        guard let target = passed.target, passed.pid != nil else { return .failed(.unsupported) }
        if let refusal = checks.held(for: passed) { return .refused(refusal) }
        if let refusal = executor.focusHolds(passed) { return .refused(refusal) }
        if world.secureInputOn() { return .refused(.secureField) }
        if let refusal = executor.gate(passed) { return .refused(refusal) }
        if world.edit.setFocused(target) == .failed { return .failed(.axError) }
        var waited = 0
        while true {
            if let refusal = checks.held(for: passed) { return .refused(refusal) }
            if let typing = checks.refocused(passed) {
                executor.note("put.focus_first \(passed.body.actionId) \(waited)ms")
                return body(typing)
            }
            if waited >= Self.waitMs { return .failed(.noEffect) }
            world.sleepMs(Self.pollMs)
            waited += Self.pollMs
        }
    }

    /// web-act (live 2026-12-22: "tap Address and search bar" failed `unsupported`): a tap on a text field
    /// (ActPress.focusRoles, judged by `ActPress.judgeTarget`, never secure) takes keyboard focus with the same
    /// one `kAXFocused = true` write, right after the effect gate and a Secure Event Input check. Verified only
    /// when the pid's focus is then exactly the target (already focused: verified, nothing written).
    func tap(_ passed: ActChecks.Passed) -> Outcome {
        guard let target = passed.target, let pid = passed.pid else { return .failed(.unsupported) }
        if let refusal = checks.held(for: passed) { return .refused(refusal) }  // security pass LOW
        if case .element(let node, let owner) = world.focus(pid), owner == pid, node == target {
            return Outcome(status: .verified, reason: nil, actUs: 0, verifyUs: 0)
        }
        if world.secureInputOn() { return .refused(.secureField) }
        if let refusal = executor.gate(passed) { return .refused(refusal) }
        let start = world.nowNs()
        if world.edit.setFocused(target) == .failed { return .failed(.axError) }
        let wrote = world.nowNs()
        var waited = 0
        while true {
            if checks.held(for: passed) != nil {  // the write may have landed: never "nothing happened"
                return Outcome(status: .unverifiable, reason: nil, actUs: ActExecutor.micros(wrote - start))
            }
            if case .element(let node, let owner) = world.focus(pid), owner == pid, node == target {
                executor.note("tap.focus \(passed.body.actionId) \(waited)ms")
                return Outcome(
                    status: .verified, reason: nil, actUs: ActExecutor.micros(wrote - start),
                    verifyUs: ActExecutor.micros(since: wrote, world))
            }
            if waited >= Self.waitMs { return .failed(.noEffect) }
            world.sleepMs(Self.pollMs)
            waited += Self.pollMs
        }
    }
}
