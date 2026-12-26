import Foundation
import HCInput
import HCProtocol

/// vision-core: one checked computer-use `input` as real input, every down through the `HeldLedger` (recorded
/// and journaled before it posts, so a stop releases it) and every motion through `HeldLedger.motion`.
///
/// Before any effect, the stale-click guard (design note § 2, `CuInput+Guard`): for a pointer member, the app
/// owning the window under the point must be the one the gate judged, and the element there must still be the
/// one the gate's hit-test saw (ADR 0082: by identity, `CuIdentity`); for typing and keys, the front app must
/// be that app and the focus the judged one. Then the latch, Live and the task fence are re-read before every
/// effect.
public struct CuInput: Sendable {
    public typealias Outcome = Result<Void, InputReason>

    static let dragSteps = 12
    static let clickHoldMs = 12
    static let pasteSettleMs = 250
    /// Phase A: after the warp, when the app's step column is over the point, its hover check (20 Hz) sees a
    /// pointer the user didn't move there and stays click-through (and fades) before the button goes down.
    static let ownSettleMs = 80
    /// Engine R3 item 4 (plan § 2: signals, not fixed waits): the column's step-aside is polled, not slept.
    static let ownPollMs = 10

    /// Our step column is over `point`: wait until it has stepped aside (gone from the visible windows there),
    /// polling every `ownPollMs` for up to `ownSettleMs`. Returns the cover at the end (`.none` = clear).
    static func ownStepAside(_ world: CuWorld, _ point: InputPoint) -> OwnWindows.Cover {
        var cover = world.ownCover(point)
        var waited = 0
        while cover == .passThrough, waited < ownSettleMs {
            world.sleepMs(ownPollMs)
            waited += ownPollMs
            cover = world.ownCover(point)
        }
        return cover
    }

    let checks: CuChecks
    let ledger: HeldLedger
    var world: CuWorld { checks.world }

    public init(checks: CuChecks, ledger: HeldLedger) {
        self.checks = checks
        self.ledger = ledger
    }

    /// `before`: called once before the target check (ADR 0082's change snapshot, bounded to 150 ms).
    public func execute(_ passed0: CuChecks.Passed, before: ((Int32) -> Void)? = nil) -> Outcome {
        noted(passed0, before: before).outcome
    }

    /// `execute`, with a `stale` refusal's sub-cause from the pre-post check (v1.24: the step log's `stale_why`).
    public func noted(_ passed0: CuChecks.Passed, before: ((Int32) -> Void)? = nil) -> (
        outcome: Outcome, staleWhy: StaleWhy?
    ) {
        var why: StaleWhy?
        let outcome = run(passed0, before: before) { why = $0 }
        if case .failure(.stale) = outcome { return (outcome, why) }
        return (outcome, nil)
    }

    private func run(_ passed0: CuChecks.Passed, before: ((Int32) -> Void)?, why: (StaleWhy) -> Void)
        -> Outcome
    {
        let body = passed0.body
        if let refusal = held(passed0) { return .failure(refusal) }
        switch body.member {  // vision-p2: app-level routes act on the system, not one pid's element
        case .launch: return launch(passed0)
        case .openURL: return openURL(passed0)
        case .spotlight: return spotlight(passed0)
        case .spaceLeft: return space(.spaceLeft, passed0)
        case .spaceRight: return space(.spaceRight, passed0)
        case .media: return media(passed0)  // sys-controls (ADR 0078)
        case .window: return window(passed0)
        case .files, .integration, .mapAct: return .failure(.unsupported)  // CuService / MapService
        default: break
        }
        guard let pid = passed0.pid else { return .failure(.wrongApp) }
        // security pass MEDIUM: the change snapshot first (bounded), so it never widens the check-to-post gap
        before?(pid)
        // click-identity (ADR 0082): the judged element found again; a click follows it to where it is now
        let passed: CuChecks.Passed
        switch guardTarget(passed0, pid: pid) {
        case .failure(let refusal):
            if let sub = refusal.why { why(sub) }
            return .failure(refusal.reason)
        case .success(let moved): passed = moved
        }
        if movesFocus(passed, pid: pid), let refusal = waitForTypingPause(passed) { return .failure(refusal) }
        let mods = modifiers(body.args.mods)
        switch body.member {
        case .leftClick: return click(.left, count: 1, passed, pid, mods)
        case .rightClick: return click(.right, count: 1, passed, pid, mods)
        case .middleClick: return click(.other(2), count: 1, passed, pid, mods)
        case .doubleClick: return click(.left, count: 2, passed, pid, mods)
        case .tripleClick: return click(.left, count: 3, passed, pid, mods)
        // security pass HIGH 2: a button held across steps could stay down after a halt; drags use one step
        case .leftMouseDown, .leftMouseUp: return .failure(.unsupported)
        case .mouseMove: return move(passed, pid)
        case .leftClickDrag: return drag(passed, pid, mods)
        case .scroll: return scroll(passed, pid, mods)
        case .type: return type(passed, pid)
        case .paste: return paste(passed, pid)
        case .key: return keys(passed, pid, hold: false)
        case .holdKey: return keys(passed, pid, hold: true)
        case .launch, .openURL, .spotlight, .spaceLeft, .spaceRight, .media, .window:
            return .failure(.unsupported)
        case .files, .integration, .mapAct: return .failure(.unsupported)  // CuService / MapService
        }
    }

    /// The latch, Live and the task fence (`CuChecks.held`), then the user's own input (vision-p2, ADR 0076):
    /// re-read before every effect, so a step that is running stops the moment the user moves, clicks or types.
    func held(_ passed: CuChecks.Passed) -> InputReason? {
        if let refusal = checks.held(agent: passed.agent, seq: passed.body.taskSeq) { return refusal }
        return world.userActive() ? .userActive : nil
    }

    /// vision-p2: a click on an app that isn't in front moves keyboard focus there.
    private func movesFocus(_ passed: CuChecks.Passed, pid: Int32) -> Bool {
        switch passed.body.member {
        case .leftClick, .rightClick, .middleClick, .doubleClick, .tripleClick, .leftClickDrag:
            return world.frontApp()?.pid != pid
        default:
            return false
        }
    }

    /// Phase A: our step column is over the point: wait for its hover check to see the warp (`ownStepAside`).
    /// Security pass HIGH 2: then it must be gone from the point. The column hides itself (alpha 0, which the
    /// window list's `visible` skips) when it is click-through under a pointer the user didn't put there, so any
    /// window of ours still visible at the point may take the click: `busy`, never a click on our own buttons.
    private func clearOfOwn(_ point: InputPoint) -> InputReason? {
        Self.ownStepAside(world, point) == OwnWindows.Cover.none ? nil : .busy
    }

    /// Security pass HIGH 2: re-read before every button down of a pointer member.
    private func heldAt(_ point: InputPoint, _ passed: CuChecks.Passed) -> InputReason? {
        if let refusal = held(passed) { return refusal }
        return world.ownCover(point) == OwnWindows.Cover.none ? nil : .busy
    }

    private func modifiers(_ text: String?) -> [Modifier] {
        let table: [String: Modifier] = ["cmd": .command, "ctrl": .control, "alt": .option, "shift": .shift]
        return (text ?? "").split(separator: "+").compactMap { table[String($0)] }
    }

    func posted(_ result: PostResult) -> Bool { result == .posted }

    func failure(_ result: PostResult) -> InputReason {
        result == .sealed ? .stopped : .failed
    }

    func withModifiers(_ mods: [Modifier], pid: Int32, agent: String, _ body: () -> Outcome)
        -> Outcome
    {
        var down: [Modifier] = []
        defer { for mod in down.reversed() { ledger.up(.modifier(mod), pid: pid, agent: agent) } }
        for mod in mods {
            let result = ledger.down(.modifier(mod), pid: pid, agent: agent)
            guard posted(result) else { return .failure(failure(result)) }
            down.append(mod)
        }
        return body()
    }

    private func click(
        _ button: MouseButton, count: Int, _ passed: CuChecks.Passed, _ pid: Int32, _ mods: [Modifier]
    ) -> Outcome {
        guard let point = passed.point else { return .failure(.outOfRange) }
        _ = world.warp(point)
        if let refusal = clearOfOwn(point) { return .failure(refusal) }
        return withModifiers(mods, pid: pid, agent: passed.agent) {
            for n in 1...count {
                if let refusal = heldAt(point, passed) { return .failure(refusal) }
                var stamp: Int64?
                let down = ledger.down(
                    .button(button), pid: pid, agent: passed.agent, at: point, clickState: n, started: &stamp)
                guard posted(down) else { return .failure(failure(down)) }
                world.sleepMs(Self.clickHoldMs)
                let up = ledger.up(.button(button), pid: pid, agent: passed.agent, at: point, clickState: n)
                guard posted(up) else { return .failure(failure(up)) }
            }
            return .success(())
        }
    }

    private func button(down: Bool, _ passed: CuChecks.Passed, _ pid: Int32) -> Outcome {
        guard let point = passed.point else { return .failure(.outOfRange) }
        _ = world.warp(point)
        let result =
            down
            ? ledger.down(.button(.left), pid: pid, agent: passed.agent, at: point)
            : ledger.up(.button(.left), pid: pid, agent: passed.agent, at: point)
        return posted(result) ? .success(()) : .failure(failure(result))
    }

    private func move(_ passed: CuChecks.Passed, _ pid: Int32) -> Outcome {
        guard let point = passed.point else { return .failure(.outOfRange) }
        _ = world.warp(point)
        let result = ledger.motion(.move, at: point, pid: pid)
        return posted(result) ? .success(()) : .failure(failure(result))
    }

    private func drag(_ passed: CuChecks.Passed, _ pid: Int32, _ mods: [Modifier]) -> Outcome {
        guard let from = passed.point, let to = passed.to else { return .failure(.outOfRange) }
        _ = world.warp(from)
        // the drag's events all go to the window it starts on, so only `from` must be clear of ours (`to` was
        // checked for windows of ours that take clicks in guardTarget)
        if let refusal = clearOfOwn(from) { return .failure(refusal) }
        return withModifiers(mods, pid: pid, agent: passed.agent) {
            if let refusal = heldAt(from, passed) { return .failure(refusal) }
            let down = ledger.down(.button(.left), pid: pid, agent: passed.agent, at: from)
            guard posted(down) else { return .failure(failure(down)) }
            for step in 1...Self.dragSteps {
                if let refusal = held(passed) {
                    ledger.up(.button(.left), pid: pid, agent: passed.agent, at: from)
                    return .failure(refusal)
                }
                let t = Double(step) / Double(Self.dragSteps)
                let at = InputPoint(x: from.x + (to.x - from.x) * t, y: from.y + (to.y - from.y) * t)
                ledger.motion(.drag, at: at, pid: pid)
                world.sleepMs(8)
            }
            // 2026-12-26: the up goes to `to` (the ledger used the held down's point: drags dropped nowhere)
            let up = ledger.up(.button(.left), pid: pid, agent: passed.agent, at: to)
            return posted(up) ? .success(()) : .failure(failure(up))
        }
    }

    private func scroll(_ passed: CuChecks.Passed, _ pid: Int32, _ mods: [Modifier]) -> Outcome {
        guard let point = passed.point, let amount = passed.body.args.amount,
            let direction = passed.body.args.direction
        else { return .failure(.unsupported) }
        let lines = Int32(clamping: amount * 3)
        let (dx, dy): (Int32, Int32) =
            switch direction {
            case .up: (0, lines)
            case .down: (0, -lines)
            case .left: (lines, 0)
            case .right: (-lines, 0)
            }
        _ = world.warp(point)
        // a scroll goes to the window under it
        if let refusal = clearOfOwn(point) { return .failure(refusal) }
        return withModifiers(mods, pid: pid, agent: passed.agent) {
            let result = ledger.motion(.scroll(dx: dx, dy: dy), at: point, pid: pid)
            return posted(result) ? .success(()) : .failure(failure(result))
        }
    }

    /// Paste-first for more than one character (the user's pasteboard saved and put back); one character is a
    /// keystroke carrying its own Unicode text.
    private func type(_ passed: CuChecks.Passed, _ pid: Int32) -> Outcome {
        guard let text = passed.body.args.text, !text.isEmpty else { return .failure(.unsupported) }
        let units = Array(text.utf16)
        // security pass HIGH A1: "\r\n" is one grapheme; any text with a line break is pasted, never stroked
        if text.count == 1, units.count <= HeldLedger.maxUnicodeUnits, !text.contains(where: \.isNewline) {
            return stroke(.key(0), text: units, passed, pid)
        }
        return pasteText(text, pid: pid, passed)
    }

    /// vision-p2: `paste` always pastes, even one character.
    private func paste(_ passed: CuChecks.Passed, _ pid: Int32) -> Outcome {
        guard let text = passed.body.args.text, !text.isEmpty else { return .failure(.unsupported) }
        return pasteText(text, pid: pid, passed)
    }

    /// The text on the pasteboard (saved and put back by `world.paste`), then ⌘V to `pid` through the ledger.
    func pasteText(_ text: String, pid: Int32, _ passed: CuChecks.Passed) -> Outcome {
        guard let combo = KeyCombo.parse("cmd+v"),
            case .success(let code) = KeyLayout.keycode(for: combo, source: world.layout)
        else { return .failure(.unsupported) }
        var outcome: Outcome = .failure(.failed)
        let pasted = world.paste(text) {
            if let refusal = held(passed) {
                outcome = .failure(refusal)
                return false
            }
            outcome = withModifiers([.command], pid: pid, agent: passed.agent) {
                stroke(.key(code), text: [], passed, pid)
            }
            world.sleepMs(Self.pasteSettleMs)
            return (try? outcome.get()) != nil
        }
        if let refusal = checks.held(agent: passed.agent, seq: passed.body.taskSeq) {
            return .failure(refusal)
        }
        return pasted ? .success(()) : outcome
    }

    func stroke(_ input: HeldInput, text: [UInt16], _ passed: CuChecks.Passed, _ pid: Int32)
        -> Outcome
    {
        var stamp: Int64?
        let down = ledger.down(input, pid: pid, agent: passed.agent, text: text, started: &stamp)
        guard posted(down) else { return .failure(failure(down)) }
        let up = ledger.up(input, pid: pid, agent: passed.agent, expecting: stamp, text: text)
        return posted(up) ? .success(()) : .failure(failure(up))
    }

    private func keys(_ passed: CuChecks.Passed, _ pid: Int32, hold: Bool) -> Outcome {
        guard let text = passed.body.args.text, let combo = KeyCombo.parse(text),
            !SystemCombos.isSystem(combo),
            case .success(let code) = KeyLayout.keycode(for: combo, source: world.layout),
            !ReservedShortcuts.isReserved(combo, keycode: code)
        else { return .failure(.unsupported) }
        let mods = Modifier.allCases.filter { combo.modifiers.contains($0) }
        let times = hold ? 1 : max(1, min(20, passed.body.args.repeat ?? 1))
        return withModifiers(mods, pid: pid, agent: passed.agent) {
            for _ in 0..<times {
                if let refusal = held(passed) { return .failure(refusal) }
                if !hold {
                    if case .failure(let why) = stroke(.key(code), text: [], passed, pid) {
                        return .failure(why)
                    }
                    continue
                }
                var stamp: Int64?
                let down = ledger.down(.key(code), pid: pid, agent: passed.agent, started: &stamp)
                guard posted(down) else { return .failure(failure(down)) }
                var waited = 0
                let total = passed.body.args.durationMs ?? 0
                while waited < total, held(passed) == nil {
                    world.sleepMs(20)
                    waited += 20
                }
                ledger.up(.key(code), pid: pid, agent: passed.agent, expecting: stamp)
            }
            return .success(())
        }
    }
}
