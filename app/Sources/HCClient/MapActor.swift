import Foundation
import HCAccess
import HCInput
import HCProtocol

/// Live map actor (docs/engine/plan.md § 10.5): one map action as real mouse and keyboard events, never
/// AXPress on web content. Every event goes through the HeldLedger (tagged with our event-source marker, so
/// the user's own input is told apart and always wins); the latch, Live, the task fence and the user's input are
/// re-read before every event. The verifier then judges the effect (§ 10.6).
struct MapActor {
    static let moveWaitMs = 50
    static let moveMaxMs = 1000
    static let pointGapMs = 50
    static let eventGapMs = 15
    static let focusWaitMs = 500
    static let chunkUnits = 16

    struct Done: Equatable {
        var status: InputStatus
        var reason: InputReason?
        var outcome: MapOutcome?
    }

    let input: CuInput
    let store: MapStore
    let ax: any MapAX
    let verifier: MapVerifier
    /// The element at a global point, with the CuHit geometry fallback for container answers.
    let hitAt: @Sendable (Int32, Double, Double) -> AXNode?
    let nowMs: @Sendable () -> Int
    var world: CuWorld { input.world }

    func run(_ passed: CuChecks.Passed, _ args: MapActArgs) -> Done {
        let t0 = nowMs()
        var timings = MapTimings()
        func blocked(_ reason: InputReason, route: MapRoute = .click) -> Done {
            Done(
                status: .refused, reason: reason,
                outcome: MapOutcome(outcome: .blocked, effectSeen: .none, routeUsed: route, timings: timings))
        }
        guard let pid = passed.pid else { return blocked(.wrongApp) }
        let route: MapRoute = args.kind == .type ? .type : args.kind == .key ? .keys : .click
        guard let (snap, el) = locate(pid, args) else { return blocked(.stale, route: route) }
        guard el.role == args.judged.role, el.label == args.judged.label,
            el.isSensitive == args.judged.sensitive
        else { return blocked(.stale, route: route) }
        if !el.enabled { return blocked(.disabled, route: route) }
        if args.kind == .type, el.isSensitive || world.secureInputOn() {
            return blocked(.secureField, route: route)
        }
        guard world.frontApp()?.pid == pid else { return blocked(.stale, route: route) }
        timings.findMs = nowMs() - t0
        let text = args.kind == .type ? passed.body.args.text : nil
        let before = verifier.facts(snap, el, text: text)
        let t1 = nowMs()
        let acted: InputReason?
        switch args.kind {
        case .click: acted = click(el, snap, passed, pid, &timings)
        case .focus: acted = focus(el, snap, passed, pid, &timings)
        case .type: acted = focus(el, snap, passed, pid, &timings) ?? type(text, el, passed, pid)
        case .key: acted = focus(el, snap, passed, pid, &timings) ?? key(passed.body.args.text, passed, pid)
        }
        timings.actMs = max(0, nowMs() - t1 - timings.checkMs)
        if let acted {
            let refusal: Set<InputReason> = [
                .stale, .covered, .disabled, .secureField, .busy, .userActive, .outOfRange,
            ]
            if refusal.contains(acted) || acted == .stopped || acted == .notArmed || acted == .replaced {
                return blocked(acted, route: route)
            }
            return Done(
                status: .failed, reason: acted,
                outcome: MapOutcome(outcome: .noEffect, effectSeen: .none, routeUsed: route, timings: timings)
            )
        }
        store.watch(pid)
        let t2 = nowMs()
        let expected: MapExpected = args.kind == .focus && args.expected == .any ? .any : args.expected
        let (outcome, effect, _) = verifier.judge(
            expected, before: before, target: args.kind == .focus ? nil : el.node,
            now: { verifier.facts(snap, el, text: text) }, sleepMs: { world.sleepMs($0) },
            halted: { input.held(passed) != nil })
        timings.verifyMs = nowMs() - t2
        return Done(
            status: .done, reason: nil,
            outcome: MapOutcome(outcome: outcome, effectSeen: effect, routeUsed: route, timings: timings))
    }

    /// The element the action names: from its own version, else found again by role and label in a fresh map
    /// (§ 3: "if the map has changed, find the target again before acting"); exactly one match, or nil.
    func locate(_ pid: Int32, _ args: MapActArgs) -> (MapSnapshot, MapElement)? {
        guard let judged = store.element(pid, version: args.mapVersion, id: args.elementId) else {
            return nil
        }
        let fresh = store.build(pid: pid, text: nil, boxes: false) ?? store.current(pid)
        guard let snap = fresh, !snap.stale else { return nil }
        if snap.version == args.mapVersion, let same = snap.element(args.elementId) { return (snap, same) }
        if ax.read(judged.node).status == .ok, let kept = store.current(pid) {
            return (kept, judged)  // the element itself is still there (other parts of the page changed)
        }
        let matches = snap.elements.filter { $0.role == judged.role && $0.label == judged.label }
        return matches.count == 1 ? (snap, matches[0]) : nil
    }

    /// § 10.5 steps 1-5: a stable frame, a clear point checked twice, then move / down / up.
    func click(
        _ el: MapElement, _ snap: MapSnapshot, _ passed: CuChecks.Passed, _ pid: Int32,
        _ timings: inout MapTimings
    ) -> InputReason? {
        let c0 = nowMs()
        guard let frame = stableFrame(el) else { return .stale }
        guard let visible = (snap.visible ?? frame).intersection(frame) else { return .outOfRange }
        guard let point = clearPoint(visible, el.node, pid) else {
            timings.checkMs = nowMs() - c0
            return .covered
        }
        timings.checkMs = nowMs() - c0
        return post(point, passed, pid)
    }

    /// Reads the frame until two reads agree (moved: wait 50 ms, again, at most 1 s); a changed label is stale.
    func stableFrame(_ el: MapElement) -> AXRect? {
        var last = el.frame
        var waited = 0
        while true {
            let r = ax.read(el.node)
            guard r.status == .ok, let f = r.frame, f.isUsable else { return nil }
            if !el.labelIsInferred, (r.title ?? r.description) != el.label, el.label != nil { return nil }
            if f.close(to: last) { return f }
            if waited >= Self.moveMaxMs { return nil }
            last = f
            world.sleepMs(Self.moveWaitMs)
            waited += Self.moveWaitMs
        }
    }

    /// The centre, unless another control answers there; then the next clear point. Each point is checked
    /// twice ~50 ms apart (Chromium's first answer may be an estimate), accepting the target, its child or its
    /// parent.
    func clearPoint(_ box: AXRect, _ target: AXNode, _ pid: Int32) -> InputPoint? {
        let fractions: [(Double, Double)] = [(0.5, 0.5), (0.25, 0.5), (0.75, 0.5), (0.5, 0.25), (0.5, 0.75)]
        let parent = ax.parent(target)
        for (fx, fy) in fractions {
            let p = InputPoint(x: box.x + box.width * fx, y: box.y + box.height * fy)
            guard accepts(hitAt(pid, p.x, p.y), target, parent) else { continue }
            world.sleepMs(Self.pointGapMs)
            if accepts(hitAt(pid, p.x, p.y), target, parent) { return p }
        }
        return nil
    }

    func accepts(_ hit: AXNode?, _ target: AXNode, _ parent: AXNode?) -> Bool {
        guard let hit else { return false }
        if hit == target || hit == parent { return true }
        var up = ax.parent(hit)
        for _ in 0..<4 {
            guard let at = up else { return false }
            if at == target { return true }
            up = ax.parent(at)
        }
        return false
    }

    /// Move, ~15 ms, down, ~15 ms, up (click state 1), each behind the user-input and own-window checks.
    func post(_ point: InputPoint, _ passed: CuChecks.Passed, _ pid: Int32) -> InputReason? {
        if let refusal = input.held(passed) { return refusal }
        if world.ownCover(point) == .blocking { return .busy }
        guard world.appAt(point)?.pid == pid else { return .stale }
        _ = world.warp(point)
        if world.ownCover(point) == .passThrough { world.sleepMs(CuInput.ownSettleMs) }
        guard world.ownCover(point) == OwnWindows.Cover.none else { return .busy }
        guard input.posted(input.ledger.motion(.move, at: point, pid: pid)) else { return .failed }
        world.sleepMs(Self.eventGapMs)
        if let refusal = input.held(passed) { return refusal }
        var stamp: Int64?
        let down = input.ledger.down(
            .button(.left), pid: pid, agent: passed.agent, at: point, clickState: 1, started: &stamp)
        guard input.posted(down) else { return input.failure(down) }
        world.sleepMs(Self.eventGapMs)
        let up = input.ledger.up(.button(.left), pid: pid, agent: passed.agent, at: point, clickState: 1)
        return input.posted(up) ? nil : input.failure(up)
    }

    /// Focus confirmed before any typing (§ 10.5 typing 1): already focused, or clicked and then seen focused.
    func focus(
        _ el: MapElement, _ snap: MapSnapshot, _ passed: CuChecks.Passed, _ pid: Int32,
        _ timings: inout MapTimings
    ) -> InputReason? {
        let app = ax.application(pid: pid)
        if holdsFocus(ax.focused(app), el.node) { return nil }
        if let refusal = click(el, snap, passed, pid, &timings) { return refusal }
        var waited = 0
        while waited < Self.focusWaitMs {
            world.sleepMs(Self.pointGapMs)
            waited += Self.pointGapMs
            if holdsFocus(ax.focused(app), el.node) { return nil }
            if let refusal = input.held(passed) { return refusal }
        }
        return .failed
    }

    func holdsFocus(_ focused: AXNode?, _ target: AXNode) -> Bool {
        guard let focused else { return false }
        if focused == target { return true }
        var up = ax.parent(focused)
        for _ in 0..<3 {
            guard let at = up else { return false }
            if at == target { return true }
            up = ax.parent(at)
        }
        return false
    }

    /// Select all, then the text as Unicode key events of at most 16 UTF-16 units, never splitting a character;
    /// modifiers clear on each event (the ledger's flags for this pid). A line break is never typed (Return is
    /// a `key` step, judged by the gate).
    func type(_ text: String?, _ el: MapElement, _ passed: CuChecks.Passed, _ pid: Int32) -> InputReason? {
        guard let text, !text.isEmpty, !text.contains(where: \.isNewline) else { return .unsupported }
        if world.secureInputOn() { return .secureField }
        if MapRoles.text.contains(el.role), let refusal = key("cmd+a", passed, pid) { return refusal }
        for chunk in Self.chunks(text) {
            if let refusal = input.held(passed) { return refusal }
            if case .failure(let why) = input.stroke(.key(0), text: chunk, passed, pid) { return why }
        }
        return nil
    }

    static func chunks(_ text: String) -> [[UInt16]] {
        var out: [[UInt16]] = []
        var current: [UInt16] = []
        for character in text {
            let units = Array(String(character).utf16)
            if !current.isEmpty, current.count + units.count > chunkUnits {
                out.append(current)
                current = []
            }
            if units.count > chunkUnits { return [] }  // one character longer than an event can carry
            current += units
        }
        if !current.isEmpty { out.append(current) }
        return out
    }

    /// One key combo (Return, Tab, Escape, ...) as a real key; system and reserved shortcuts are refused.
    func key(_ text: String?, _ passed: CuChecks.Passed, _ pid: Int32) -> InputReason? {
        guard let text, let combo = KeyCombo.parse(text), !SystemCombos.isSystem(combo),
            case .success(let code) = KeyLayout.keycode(for: combo, source: world.layout),
            !ReservedShortcuts.isReserved(combo, keycode: code)
        else { return .unsupported }
        if let refusal = input.held(passed) { return refusal }
        let mods = Modifier.allCases.filter { combo.modifiers.contains($0) }
        let done = input.withModifiers(mods, pid: pid, agent: passed.agent) {
            input.stroke(.key(code), text: [], passed, pid)
        }
        if case .failure(let why) = done { return why }
        return nil
    }
}
