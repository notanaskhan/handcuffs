import Foundation
import HCAccess
import HCInput
import HCProtocol

/// keystroke-typing (F184, widened by the human 2026-12-22: "i want typing to work everywhere"): the fallback for
/// editable fields that ignore AX text writes (Chrome web inputs and contenteditable editors, Electron apps).
/// `TextInsert` and `TextSet` call it only after their one `kAXSelectedText` write read back unchanged (or the
/// attribute isn't settable), with the caret already where the text goes. It types exactly the gated text:
///
/// - Refused before any key (`unsupported`): empty text, text over `lengthCap` UTF-16 units, any control
///   character but `\n` (C0, DEL, C1), tab, `\r`, U+2028/U+2029, bidi controls, a `\n` into a single-line
///   field, a grapheme cluster longer than one event carries, a value that can't be read (no read-back).
/// - The text goes out as key events carrying Unicode strings (`HeldLedger.maxUnicodeUnits` units each, never
///   splitting a grapheme cluster), all through `HeldLedger` to the target pid, each down followed by its up.
///   A `\n` is Shift+Return (a soft line break: it never sends; a send is the planner's own `keys return`).
/// - Before every down: the stop latch, Live, the task fence, Secure Event Input, the judged focus (the target
///   itself) and the frontmost app unchanged since the step's observation (ladder row 11). A failure stops typing and the ups for
///   anything held go out (`releaseHeld`); a stop's `releaseAll` already sealed the ledger.
/// - After the first text chunk the field must show it within `probeMs` (an app that ignores the Unicode
///   string and translates the keycode would type the wrong letter): else typing stops, `unverifiable`.
/// - The read-back polls up to `readBackMs`: byte-exact (or an inline completion, for `set`) is `verified` with
///   the proven range; equal after NFC and NBSP/line-break folding (rich editors) is `verified` without one;
///   anything else once keys went out is `unverifiable` (never a retry, never "nothing happened").
/// Field text is never logged; notes carry ids and counts only.
public struct TextType {
    typealias Outcome = ActExecutor.Outcome

    /// kVK_ANSI_A carries the Unicode string; kVK_Return (36) with Shift is a soft line break.
    public static let carrierKey: UInt16 = 0
    public static let returnKey: UInt16 = 36
    public static let lengthCap = 4000
    static let chunkGapMs = 1
    static let probeMs = 400
    static let readBackMs = 1000
    static let pollMs = 10
    /// Security pass LOW: a late AX write (Chrome applies them asynchronously) gets this long to show first.
    static let settleMs = 100

    /// Security pass HIGH: never typed into: terminals, code editors and IDEs (a terminal or an editor's own
    /// terminal panel runs what is typed; vim/mutt/an agent's menu act on single letters). Exactly risk.toml's
    /// `[high_risk_app]` bundles (a drift test pins it); a family id matches nested ids on a dot boundary. The AX
    /// write path there is unchanged; only the keystroke fallback is off.
    public static let noTypingBundles: [String] = [
        "com.apple.installer", "com.apple.ScriptEditor2", "com.apple.Automator", "com.apple.shortcuts",
        "com.apple.Terminal", "com.googlecode.iterm2", "dev.warp.Warp-Stable", "com.mitchellh.ghostty",
        "net.kovidgoyal.kitty", "com.github.wez.wezterm", "org.alacritty", "com.microsoft.VSCode",
        "com.todesktop.230313mzl4w4u92", "dev.zed.Zed", "com.apple.dt.Xcode", "com.microsoft.VSCodeInsiders",
        "com.vscodium", "com.jetbrains", "com.sublimetext", "com.exafunction.windsurf", "co.zeit.hyper",
        "org.tabby",
    ]

    /// Casefolded, exact or on a dot boundary (com.jetbrains covers com.jetbrains.pycharm).
    public static func typingAllowed(in bundleID: String) -> Bool {
        let id = bundleID.lowercased()
        return !noTypingBundles.contains { family in
            let family = family.lowercased()
            return id == family || id.hasPrefix(family + ".")
        }
    }

    public enum Chunk: Equatable, Sendable {
        case text([UInt16])
        case lineBreak
    }

    /// Where the text goes: the field's units before, and the span the typing replaces (the caret's selection).
    struct Spot {
        let before: [UInt16]
        let location: Int
        let replaced: Int
        /// `set`: an inline completion selected after the text also verifies.
        let completes: Bool

        func expected(_ typed: [UInt16]) -> [UInt16] {
            Array(before[..<location]) + typed + Array(before[(location + replaced)...])
        }
    }

    let executor: ActExecutor
    private var checks: ActChecks { executor.checks }
    private var world: ActWorld { executor.world }

    /// The chunks for `text` into a field of `role`, or nil when the text may not be typed there.
    public static func chunks(_ text: String, role: String) -> [Chunk]? {
        let units = Array(text.utf16)
        guard !units.isEmpty, units.count <= lengthCap, ActChecks.textRoles.contains(role) else { return nil }
        let multiLine = !TextInsert.singleLineRoles.contains(role)
        for scalar in text.unicodeScalars where forbidden(scalar, multiLine: multiLine) { return nil }
        var chunks: [Chunk] = []
        var run: [UInt16] = []
        for character in text {
            if character == "\n" {
                if !run.isEmpty { chunks.append(.text(run)) }
                run = []
                chunks.append(.lineBreak)
                continue
            }
            let piece = Array(String(character).utf16)
            guard piece.count <= HeldLedger.maxUnicodeUnits else { return nil }
            if run.count + piece.count > HeldLedger.maxUnicodeUnits {
                chunks.append(.text(run))
                run = []
            }
            run += piece
        }
        if !run.isEmpty { chunks.append(.text(run)) }
        return chunks
    }

    /// C0 (but `\n` into a multi-line field), DEL, C1, the Unicode line and paragraph separators, bidi controls,
    /// and (security pass LOW) every other invisible format character (category Cf, tag characters included)
    /// but the zero-width joiner inside emoji.
    static func forbidden(_ scalar: Unicode.Scalar, multiLine: Bool) -> Bool {
        let value = scalar.value
        if value == 0x0A { return !multiLine }
        if value == 0x200D { return false }
        if scalar.properties.generalCategory == .format { return true }
        if value < 0x20 || (0x7F...0x9F).contains(value) { return true }
        if value == 0x2028 || value == 0x2029 || value == 0x061C || value == 0x200E || value == 0x200F {
            return true
        }
        return (0x202A...0x202E).contains(value) || (0x2066...0x2069).contains(value)
    }

    /// Types `text` at `spot` into the judged focus `node`. `fallback` is the AX write's own outcome, answered
    /// unchanged when typing isn't allowed or the caret isn't where the text goes.
    func run(_ text: String, node: AXNode, spot: Spot, fallback: Outcome, _ passed: ActChecks.Passed)
        -> Outcome
    {
        guard let role = passed.targetRole, let chunks = Self.chunks(text, role: role), passed.focus == node,
            let pid = passed.pid, Self.typingAllowed(in: passed.body.app.bundleId)
        else { return fallback }
        guard let caret = world.edit.selectedRange(node), caret.location == spot.location,
            caret.length == spot.replaced
        else { return fallback }
        guard let front = checks.steps.entry(pid: pid)?.frontmostPID else { return fallback }
        if let late = settle(node, spot: spot, text: text, passed) { return late }
        if let refusal = checks.held(for: passed) ?? executor.gate(passed) { return .refused(refusal) }
        let start = world.nowNs()
        var state = Typing()
        for chunk in chunks {
            if state.typedChunks > 0 { world.sleepMs(Self.chunkGapMs) }
            let sequence: [(HeldInput, [UInt16])]
            switch chunk {
            case .text(let units): sequence = [(.key(Self.carrierKey), units)]
            case .lineBreak: sequence = [(.modifier(.shift), []), (.key(Self.returnKey), [])]
            }
            guard press(sequence, pid: pid, front: front, &state, passed) else { break }
            state.typedChunks += 1
            if case .text(let units) = chunk { state.typed += units } else { state.typed.append(0x0A) }
            if !state.probed, case .text = chunk {
                state.probed = true
                if !poll(spot.expected(state.typed), spot: spot, ms: Self.probeMs, passed) {
                    state.probeFailed = true
                    break
                }
            }
        }
        let act = ActExecutor.micros(since: start, world)
        executor.note("put.typed \(passed.body.actionId) \(state.typedChunks)/\(chunks.count) chunks")
        if state.upFailed {
            executor.endLive()
            return Outcome(status: .failed, reason: .axError, actUs: act)
        }
        guard state.typedChunks == chunks.count, !state.probeFailed else {
            if state.anyKey { return Outcome(status: .unverifiable, reason: nil, actUs: act) }
            if let after = checks.held(for: passed) { return .refused(after) }
            if state.sealed { return .refused(.stopped) }
            if state.gone { return .refused(.unreachable) }
            if let reason = state.stopReason { return .refused(reason) }
            return Outcome(status: .failed, reason: .axError, actUs: act)
        }
        let typedAt = world.nowNs()
        let target = spot.expected(state.typed)
        let matched = poll(target, spot: spot, ms: Self.readBackMs, passed)
        var outcome = Outcome(
            status: matched ? .verified : .unverifiable, reason: nil, actUs: act,
            verifyUs: ActExecutor.micros(since: typedAt, world))
        if matched, let value = world.edit.value(node), UTF16Bytes.same(value, target) {
            outcome.range = ActExecutor.provenRange(
                location: spot.location, count: state.typed.count, caret: world.edit.selectedRange(node))
        }
        return outcome
    }

    private struct Typing {
        var typed: [UInt16] = []
        var typedChunks = 0
        var anyKey = false
        var probed = false
        var probeFailed = false
        var upFailed = false
        var sealed = false
        var gone = false
        var stopReason: ActReason?
        var pinned: Int64?
        var step = 0
    }

    /// One chunk's downs in order, then its ups in reverse. False when typing must stop.
    private func press(
        _ sequence: [(HeldInput, [UInt16])], pid: Int32, front: Int32?, _ state: inout Typing,
        _ passed: ActChecks.Passed
    ) -> Bool {
        var held: [(HeldInput, [UInt16])] = []
        var going = true
        for (input, units) in sequence {
            if let reason = beforeDown(front: front, passed) {
                state.stopReason = reason
                going = false
                break
            }
            var stamp: Int64?
            let result = executor.ledger.down(
                input, pid: pid, agent: passed.agent, expecting: state.pinned, text: units, started: &stamp)
            if state.pinned == nil { state.pinned = stamp }
            state.step += 1
            executor.betweenEvents(state.step)
            if result == .posted || result == .failed { held.append((input, units)) }
            if result == .posted {
                if case .key = input { state.anyKey = true }
                continue
            }
            if result == .sealed { state.sealed = true }
            if result == .gone { state.gone = true }
            going = false
            break
        }
        for (input, units) in held.reversed() {
            var result = executor.ledger.up(
                input, pid: pid, agent: passed.agent, expecting: state.pinned, text: units)
            state.step += 1
            executor.betweenEvents(state.step)
            if result == .failed {
                result = executor.ledger.up(
                    input, pid: pid, agent: passed.agent, expecting: state.pinned, text: units)
                state.step += 1
                executor.betweenEvents(state.step)
            }
            if result == .failed || result == .invalid {
                state.upFailed = true
                going = false
            }
        }
        return going
    }

    /// Security pass LOW: before the first key, the field gets `settleMs` to show a late AX write. It landing as
    /// the whole text is `verified`; any other change is a mismatch (never typed over); still unchanged, nil.
    private func settle(_ node: AXNode, spot: Spot, text: String, _ passed: ActChecks.Passed) -> Outcome? {
        let full = spot.expected(Array(text.utf16))
        var waited = 0
        while waited < Self.settleMs {
            world.sleepMs(Self.pollMs)
            waited += Self.pollMs
            if let refusal = checks.held(for: passed) { return .refused(refusal) }
            guard let value = world.edit.value(node) else { continue }
            if UTF16Bytes.same(value, spot.before) { continue }
            if UTF16Bytes.same(value, full) { return Outcome(status: .verified, reason: nil) }
            return .failed(.mismatch)
        }
        return nil
    }

    /// Latch, Live, fence, Secure Event Input, the judged focus, the frontmost app, then the latch again.
    private func beforeDown(front: Int32?, _ passed: ActChecks.Passed) -> ActReason? {
        if let refusal = checks.held(for: passed) { return refusal }
        if world.secureInputOn() { return .secureField }
        if let refusal = executor.focusHolds(passed) { return refusal }
        if world.frontmostPID() != front { return .focusChanged }
        return checks.held(for: passed)
    }

    /// Polls the target's value until it shows `expected` (byte-exact, an inline completion, or folded), for at
    /// most `ms`; a stop ends the wait.
    private func poll(_ expected: [UInt16], spot: Spot, ms: Int, _ passed: ActChecks.Passed) -> Bool {
        guard let node = passed.target else { return false }
        let folded = Self.fold(expected)
        var waited = 0
        while true {
            if let value = world.edit.value(node) {
                if UTF16Bytes.same(value, expected) { return true }
                let selection = spot.completes ? world.edit.selectedRange(node) : nil
                if TextSet(executor: executor).completes(value, expected, selection) { return true }
                if Self.fold(Array(value.utf16)) == folded { return true }
            }
            if waited >= ms || checks.held(for: passed) != nil { return false }
            world.sleepMs(Self.pollMs)
            waited += Self.pollMs
        }
    }

    /// NFC, NBSP as a space, CR / CRLF / U+2028 / U+2029 as `\n`: how rich web editors echo typed text.
    static func fold(_ units: [UInt16]) -> [UInt16] {
        let nfc = String(decoding: units, as: UTF16.self).precomposedStringWithCanonicalMapping
        var out: [UInt16] = []
        var previousCR = false
        for unit in nfc.utf16 {
            switch unit {
            case 0x00A0: out.append(0x20)
            case 0x0D: out.append(0x0A)
            case 0x0A: if !previousCR { out.append(0x0A) }
            case 0x2028, 0x2029: out.append(0x0A)
            default: out.append(unit)
            }
            previousCR = unit == 0x0D
        }
        return out
    }
}
