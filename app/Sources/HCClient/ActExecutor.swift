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
/// - `insert` (F058): `TextInsert`: set the insertion point, then one `kAXSelectedText` write, read back
///   byte-exact; read back unchanged, `TextType` types it instead (F184, keystroke-typing).
/// - `press` (F057): `ActPress`: one AXPress on the re-verified target, then the read-back.
/// - `replace_range` (F063): `TextRestore`: only if the field holds exactly `expect` at the range.
/// - `set` (chrome-typing): `TextSet`: the whole value of a focused single-line field, as a range insert.
/// Everything else answers `failed/unsupported` without an effect (§ 0: F059–F060 own them).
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
        /// F062: an insert's range, proven by the read-back and one caret read (`provenRange`); else nil.
        public var range: InsertedRange?
        /// pointer-click (v1.13): the click-ladder rung that acted (taps only).
        public var via: ClickVia?

        public init(
            status: ActStatus, reason: ActReason?, actUs: Int64? = nil, verifyUs: Int64? = nil,
            range: InsertedRange? = nil, via: ClickVia? = nil
        ) {
            self.via = via
            self.status = status
            self.reason = reason
            self.actUs = actUs
            self.verifyUs = verifyUs
            self.range = range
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
    /// F058: the insert plan, before the first write. A test seam only: F062 journals in the brain (ADR 0048),
    /// so production passes none and the client keeps no copy of typed text.
    let onPlan: @Sendable (InsertPlan) -> Void
    /// F058: one fixed log line (ids and cause codes only, never field text).
    let note: @Sendable (String) -> Void

    public init(
        checks: ActChecks, ledger: HeldLedger, endLive: @escaping @Sendable () -> Void,
        sleepGap: SleepGap? = nil, onSleep: @escaping @Sendable () -> Void = {},
        betweenEvents: @escaping @Sendable (Int) -> Void = { _ in },
        onPlan: @escaping @Sendable (InsertPlan) -> Void = { _ in },
        note: @escaping @Sendable (String) -> Void = { _ in }
    ) {
        self.checks = checks
        self.ledger = ledger
        self.endLive = endLive
        self.sleepGap = sleepGap
        self.onSleep = onSleep
        self.betweenEvents = betweenEvents
        self.onPlan = onPlan
        self.note = note
    }

    var world: ActWorld { checks.world }

    /// F062 (docs/sprints/F062.md § 2, Rev 2 R10): the inserted span, only if the caret read right after the
    /// byte-exact read-back sits exactly after it (empty selection) and the span fits the wire's Int32.
    public static func provenRange(location: Int, count: Int, caret: (location: Int, length: Int)?)
        -> InsertedRange?
    {
        guard let caret, caret.length == 0, location >= 0, count >= 0,
            location <= Int(Int32.max) - count, caret.location == location + count
        else { return nil }
        return InsertedRange(location: location, length: count)
    }

    /// The effect gate: latch, Live, the sleep gap, then the ticket's expiry, right before an effect.
    func gate(_ passed: ActChecks.Passed) -> ActReason? {
        if let refusal = checks.held(for: passed) { return refusal }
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
        case .insert(let text, let at):  // F060: focus the target first when the ladder allowed it
            return FocusFirst(executor: self).run(passed) { TextInsert(executor: self).run(text, at: at, $0) }
        case .set(let text):  // chrome-typing: put … replace
            return FocusFirst(executor: self).run(passed) { TextSet(executor: self).run(text, $0) }
        case .replaceRange(let text, let location, let length, let expect):  // F063: the undo's restore
            return TextRestore(executor: self).run(
                text, location: location, length: length, expect: expect, passed)
        default: return .failed(.unsupported)
        }
    }

    // MARK: launch

    private func launch(_ bundleID: String, _ passed: ActChecks.Passed) -> Outcome {
        let url: URL
        switch world.launcher.trusted(bundleID) {
        case .trusted(let found): url = found
        case .untrusted: return checks.held(for: passed).map(Outcome.refused) ?? .failed(.unsupported)
        case .timedOut: return checks.held(for: passed).map(Outcome.refused) ?? .failed(.timeout)  // W2
        }
        let start = world.nowNs()
        if world.launcher.isRunning(url, bundleID) {
            // music-fixes (human 2026-12-22): "open X" shows X. Opening a running app again brings it to the
            // front (`LaunchTrust.open`, activating), behind the same gate as a cold launch.
            if let refusal = gate(passed) { return .refused(refusal) }
            guard world.launcher.open(url) else { return .failed(.axError) }
            return Outcome(
                status: .verified, reason: nil, actUs: Self.micros(since: start, world), verifyUs: 0)
        }
        if let refusal = gate(passed) { return .refused(refusal) }
        guard world.launcher.open(url) else { return .failed(.axError) }
        let opened = world.nowNs()
        var waited = 0
        while waited < Self.launchWaitMs {
            if checks.held(for: passed) != nil {
                return Outcome(status: .unverifiable, reason: nil, actUs: Self.micros(opened - start))
            }
            if world.launcher.isRunning(url, bundleID) {
                return Outcome(
                    status: .verified, reason: nil, actUs: Self.micros(opened - start),
                    verifyUs: Self.micros(since: opened, world))
            }
            world.sleepMs(Self.launchPollMs)
            waited += Self.launchPollMs
        }
        if checks.held(for: passed) != nil {
            return Outcome(status: .unverifiable, reason: nil, actUs: Self.micros(opened - start))
        }
        if world.launcher.isRunning(url, bundleID) {
            return Outcome(
                status: .verified, reason: nil, actUs: Self.micros(opened - start),
                verifyUs: Self.micros(since: opened, world))
        }
        return Outcome(status: .failed, reason: .timeout, actUs: Self.micros(opened - start))
    }

    // MARK: keys

    private static let modifierOrder: [Modifier] = [.command, .shift, .option, .control, .function]

    /// The focus the ladder judged is still the app's focus (same element, same owner), or still none.
    func focusHolds(_ passed: ActChecks.Passed) -> ActReason? {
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
            if let refusal = checks.held(for: passed) { return refusal }
            if world.secureInputOn() { return .secureField }  // security review LOW 5
            if let refusal = focusHolds(passed) { return refusal }  // F064 H3: before every down
            if index == 0, KeyLayout.keycode(for: combo, source: world.layout) != .success(code) {
                return .unsupported  // security review LOW 8: the layout changed since the ladder
            }
            return checks.held(for: passed)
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
        // F061 § 11.1: once the key went out, a stop can't make it "nothing happened": it may have acted.
        if keyPosted, sealedDown || checks.held(for: passed) != nil {
            return Outcome(status: .unverifiable, reason: nil, actUs: act)
        }
        if let after = checks.held(for: passed) { return .refused(after) }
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

    static func micros(_ ns: Int64) -> Int64 { max(0, ns) / 1000 }
    static func micros(since start: Int64, _ world: ActWorld) -> Int64 { micros(world.nowNs() - start) }
}
