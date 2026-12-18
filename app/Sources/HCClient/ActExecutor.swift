import Foundation
import HCAccess
import HCInput
import HCProtocol
import HCStop

/// F049 (docs/sprints/F049.md § 2.5, Rev 2 V2/V3/V5/V8/V10): the three Slice 1 effects, each behind the
/// effect gate (latch, then Live, then the ticket's expiry) right before the effect:
/// - `launch`: trusted location and signature → kernel "already running" → gate → open without activating →
///   wait ≤ 1.5 s (latch and Live on every poll; a stop after the open is `unverifiable`).
/// - `keys`: modifier downs (cmd, shift, opt, ctrl, fn), key down, key up, modifier ups in reverse, all
///   through `HeldLedger` to the act's pid only. Before every down (F064 H3): latch, Live, secure input and
///   the judged focus. Every down after the first and every up expect the first down's process start, so a
///   reused pid never gets the rest of the combo (F064 H1). Any failure posts the ups for what is held. A
///   `.sealed` up was already released by `releaseAll`, a `.gone` one has no process left to release it in.
///   An up that fails twice ends Live (`endLive`). Reporting order: docs/sprints/F064.md Rev 2 R8.
/// - `insert at:"selection"`: an empty selection on the focused, editable target, then one
///   `kAXSelectedText` write and a read-back. Never keys as a fallback.
/// - `press` (F057): `ActPress`: one AXPress on the re-verified target, then the read-back.
/// Everything else answers `failed/unsupported` without an effect (§ 0: F058–F060 own them).
public struct ActExecutor: Sendable {
    public static let launchWaitMs = 1500
    /// W2 (Rev 3): the location and signature check's own budget, well under the 2 s ticket TTL.
    public static let trustBudgetMs = 500
    public static let launchPollMs = 25
    public static let readBackMax = 20_000

    public struct Outcome: Equatable, Sendable {
        public var status: ActStatus
        public var reason: ActReason?
        public var actUs: Int64?
        public var verifyUs: Int64?

        public init(status: ActStatus, reason: ActReason?, actUs: Int64? = nil, verifyUs: Int64? = nil) {
            self.status = status
            self.reason = reason
            self.actUs = actUs
            self.verifyUs = verifyUs
        }

        static func refused(_ reason: ActReason) -> Outcome { Outcome(status: .refused, reason: reason) }
        static func failed(_ reason: ActReason) -> Outcome { Outcome(status: .failed, reason: reason) }
    }

    let checks: ActChecks
    let ledger: HeldLedger
    let endLive: @Sendable () -> Void
    /// Security review LOW 4: the Mac sleeping since arm ends Live, checked again before every effect.
    let sleepGap: SleepGap?
    let onSleep: @Sendable () -> Void
    /// Test seam (Rev 2 V10): runs after each ledger call returns, outside the ledger lock. Production: none.
    let betweenEvents: @Sendable (Int) -> Void

    public init(
        checks: ActChecks, ledger: HeldLedger, endLive: @escaping @Sendable () -> Void,
        sleepGap: SleepGap? = nil, onSleep: @escaping @Sendable () -> Void = {},
        betweenEvents: @escaping @Sendable (Int) -> Void = { _ in }
    ) {
        self.checks = checks
        self.ledger = ledger
        self.endLive = endLive
        self.sleepGap = sleepGap
        self.onSleep = onSleep
        self.betweenEvents = betweenEvents
    }

    var world: ActWorld { checks.world }

    /// The effect gate: latch, Live, the sleep gap, then the ticket's expiry, right before an effect.
    func gate(_ passed: ActChecks.Passed) -> ActReason? {
        if let refusal = checks.held() { return refusal }
        if sleepGap?.slept() == true {
            onSleep()
            return .stopped
        }
        return world.nowNs() > passed.body.expiresNs ? .expired : nil
    }

    public func execute(_ passed: ActChecks.Passed) -> Outcome {
        switch passed.body.args {
        case .launch(let bundleID): return launch(bundleID, passed)
        case .press: return ActPress(executor: self).run(passed)
        case .keys: return keys(passed)
        case .insert(let text, .selection): return insert(text, passed)
        default: return .failed(.unsupported)
        }
    }

    // MARK: launch

    private func launch(_ bundleID: String, _ passed: ActChecks.Passed) -> Outcome {
        let url: URL
        switch world.launcher.trusted(bundleID) {
        case .trusted(let found): url = found
        case .untrusted: return checks.held().map(Outcome.refused) ?? .failed(.unsupported)
        case .timedOut: return checks.held().map(Outcome.refused) ?? .failed(.timeout)  // W2
        }
        let start = world.nowNs()
        if world.launcher.isRunning(url) {
            return Outcome(
                status: .verified, reason: nil, actUs: 0, verifyUs: Self.micros(since: start, world))
        }
        if let refusal = gate(passed) { return .refused(refusal) }
        guard world.launcher.open(url) else { return .failed(.axError) }
        let opened = world.nowNs()
        var waited = 0
        while waited < Self.launchWaitMs {
            if checks.held() != nil {
                return Outcome(status: .unverifiable, reason: nil, actUs: Self.micros(opened - start))
            }
            if world.launcher.isRunning(url) {
                return Outcome(
                    status: .verified, reason: nil, actUs: Self.micros(opened - start),
                    verifyUs: Self.micros(since: opened, world))
            }
            world.sleepMs(Self.launchPollMs)
            waited += Self.launchPollMs
        }
        if checks.held() != nil {
            return Outcome(status: .unverifiable, reason: nil, actUs: Self.micros(opened - start))
        }
        if world.launcher.isRunning(url) {
            return Outcome(
                status: .verified, reason: nil, actUs: Self.micros(opened - start),
                verifyUs: Self.micros(since: opened, world))
        }
        return Outcome(status: .failed, reason: .timeout, actUs: Self.micros(opened - start))
    }

    // MARK: keys

    private static let modifierOrder: [Modifier] = [.command, .shift, .option, .control, .function]

    /// The focus the ladder judged is still the app's focus (same element, same owner), or still none.
    private func focusHolds(_ passed: ActChecks.Passed) -> ActReason? {
        guard let pid = passed.pid else { return .wrongApp }
        switch world.focus(pid) {
        case .unreadable: return .focusChanged
        case .none: return passed.focus == nil ? nil : .focusChanged
        case .element(let node, let owner):
            if owner != pid { return .wrongApp }
            return passed.focus == node ? nil : .focusChanged
        }
    }

    private func keys(_ passed: ActChecks.Passed) -> Outcome {
        guard let combo = passed.combo, let code = passed.keycode, let pid = passed.pid else {
            return .failed(.unsupported)
        }
        if let refusal = gate(passed) { return .refused(refusal) }
        let start = world.nowNs()
        let modifiers = Self.modifierOrder.filter(combo.modifiers.contains)
        let sequence: [HeldInput] = modifiers.map { .modifier($0) } + [.key(code)]
        var held: [HeldInput] = []
        var step = 0
        func beforeDown(index: Int) -> ActReason? {
            if let refusal = checks.held() { return refusal }
            if world.secureInputOn() { return .secureField }  // security review LOW 5
            if let refusal = focusHolds(passed) { return refusal }  // F064 H3: before every down
            if index == 0, KeyLayout.keycode(for: combo, source: world.layout) != .success(code) {
                return .unsupported  // security review LOW 8: the layout changed since the ladder
            }
            return checks.held()
        }
        var stopReason: ActReason?
        var (postFailed, sealedDown, goneDown, keyPosted) = (false, false, false, false)
        var pinned: Int64?
        for (index, input) in sequence.enumerated() {
            if let reason = beforeDown(index: index) {
                stopReason = reason
                break
            }
            var stamp: Int64?
            let result = ledger.down(input, pid: pid, agent: passed.agent, expecting: pinned, started: &stamp)
            if pinned == nil { pinned = stamp }  // the start this down recorded (security review a)
            step += 1
            betweenEvents(step)
            if result == .posted {
                held.append(input)
                keyPosted = index == sequence.count - 1
                continue
            }
            switch result {
            case .sealed: sealedDown = true
            case .gone: goneDown = true  // nothing recorded: no up for it (K21)
            default: postFailed = true
            }
            if result == .failed { held.append(input) }  // security review LOW 3: its up is posted too
            break
        }
        let ups = releaseHeld(held.reversed(), pid: pid, agent: passed.agent, expecting: pinned, step: &step)
        let act = Self.micros(since: start, world)
        // Rev 2 R8: the first matching rule answers.
        if ups.failed {
            endLive()
            return Outcome(status: .failed, reason: .axError, actUs: act)
        }
        if let after = checks.held() { return .refused(after) }
        if sealedDown { return .refused(.stopped) }
        if goneDown { return .refused(.unreachable) }
        if keyPosted, ups.gone { return Outcome(status: .unverifiable, reason: nil, actUs: act) }
        if stopReason == .unsupported { return .failed(.unsupported) }
        if let stopReason { return .refused(stopReason) }
        if postFailed { return Outcome(status: .failed, reason: .axError, actUs: act) }
        return Outcome(status: .verified, reason: nil, actUs: act, verifyUs: 0)
    }

    /// Ups for everything this combo holds, in reverse, to the process instance that got the downs.
    /// `.sealed` means `releaseAll` already posted it; `.gone` means that process is gone (nothing to
    /// release). A failed up is retried once; `failed` when one still failed.
    private func releaseHeld(
        _ inputs: [HeldInput], pid: Int32, agent: String, expecting: Int64?, step: inout Int
    ) -> (failed: Bool, gone: Bool) {
        var (failed, gone) = (false, false)
        for input in inputs {
            var result = ledger.up(input, pid: pid, agent: agent, expecting: expecting)
            step += 1
            betweenEvents(step)
            if result == .failed {
                result = ledger.up(input, pid: pid, agent: agent, expecting: expecting)
                step += 1
                betweenEvents(step)
            }
            if result == .failed || result == .invalid { failed = true }
            if result == .gone { gone = true }
        }
        return (failed, gone)
    }

    // MARK: insert

    private func insert(_ text: String, _ passed: ActChecks.Passed) -> Outcome {
        guard let node = passed.target, passed.focus == node,
            let role = passed.targetRole, ActChecks.textRoles.contains(role)
        else { return .failed(.unsupported) }  // security review LOW 1 / F058 note: text roles only
        let edit = world.edit
        let before = edit.value(node)
        if let refusal = checks.held() { return .refused(refusal) }
        guard let range = edit.selectedRange(node), range.length == 0 else { return .failed(.unsupported) }
        guard edit.canSetSelectedText(node) else { return .failed(.unsupported) }
        if let refusal = checks.held() { return .refused(refusal) }
        if let refusal = focusHolds(passed) { return .refused(refusal) }
        if world.secureInputOn() { return .refused(.secureField) }  // security review LOW 5
        if let refusal = gate(passed) { return .refused(refusal) }
        let start = world.nowNs()
        switch edit.setSelectedText(node, text) {
        case .written: break
        case .timedOut:  // security review LOW 2: it may still have written
            return Outcome(status: .unverifiable, reason: nil, actUs: Self.micros(since: start, world))
        case .failed: return .failed(.axError)
        }
        let wrote = world.nowNs()
        let after = edit.value(node)
        let verify = Self.micros(since: wrote, world)
        let act = Self.micros(wrote - start)
        guard let before, let after else {
            return Outcome(status: .unverifiable, reason: nil, actUs: act, verifyUs: verify)
        }
        let grew = after.utf16.count == before.utf16.count + text.utf16.count
        let present = after.contains(text)
        return grew && present
            ? Outcome(status: .verified, reason: nil, actUs: act, verifyUs: verify)
            : Outcome(status: .failed, reason: .noEffect, actUs: act, verifyUs: verify)
    }

    static func micros(_ ns: Int64) -> Int64 { max(0, ns) / 1000 }
    static func micros(since start: Int64, _ world: ActWorld) -> Int64 { micros(world.nowNs() - start) }
}
