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
    /// The re-check right before the button goes down must finish within this, or the click is stale.
    static let stillMaxMs = 100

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
        // security review H2: the live element's role, secure flag and label (computed as the map computes
        // it) must be the judged ones, here and again right before the first event
        let judged = args.judged
        guard same(el.node, judged) else { return blocked(.stale, route: route) }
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
        case .click: acted = click(el, judged, snap, passed, pid, &timings)
        case .focus: acted = focus(el, judged, snap, passed, pid, &timings)
        case .type:
            acted = focus(el, judged, snap, passed, pid, &timings) ?? type(text, el, judged, passed, pid)
        case .key:
            acted =
                focus(el, judged, snap, passed, pid, &timings)
                ?? keyOn(el, judged, passed.body.args.text, passed, pid)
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

    /// The element the action names: from its own version; else the same node when it is still there; else
    /// found again only in place (security review H3: same role and label, every frame edge within 4 points
    /// and the same neighbours in map order), exactly one, or nil. The fresh map repeats the passes the judged
    /// version was built with, so the version doesn't move for nothing.
    /// A map younger than this (ms) with the judged version is reused as is (no full rebuild before a press).
    static let reuseMs = 150

    func locate(_ pid: Int32, _ args: MapActArgs) -> (MapSnapshot, MapElement)? {
        guard let old = store.snapshot(pid, version: args.mapVersion),
            let judged = old.element(args.elementId)
        else { return nil }
        // speed: a map of the judged version built moments ago (the brain just read it) is not rebuilt when
        // the judged node is still there; `same` and the pre-down hit check still re-read the live element
        if let young = store.current(pid), young.version == args.mapVersion, !young.stale,
            nowMs() - young.builtAtMs <= Self.reuseMs, let same = young.element(args.elementId),
            same.node == judged.node, ax.read(same.node).status == .ok
        {
            return (young, same)
        }
        let fresh = store.build(pid: pid, text: old.text, boxes: old.boxes) ?? store.current(pid)
        guard let snap = fresh, !snap.stale else { return nil }
        // the same version keeps ids for look-alike elements: the node itself must be the judged one
        if snap.version == args.mapVersion, let same = snap.element(args.elementId), same.node == judged.node
        {
            return (snap, same)
        }
        // the same node is still there: `same` re-checks it before posting
        if ax.read(judged.node).status == .ok { return (snap, judged) }
        // only a target that was unique in its own map can be found again (identical rows never slide in)
        let twins = old.elements.filter { Self.key($0) == Self.key(judged) }
        guard twins.count == 1 else { return nil }
        let around = Self.neighbours(judged, in: old)
        let matches = snap.elements.filter {
            Self.key($0) == Self.key(judged) && $0.frame.close(to: judged.frame, within: 4)
                && Self.neighbours($0, in: snap) == around
        }
        return matches.count == 1 ? (snap, matches[0]) : nil
    }

    /// The role and label of the elements just before and after `el` in map order.
    static func neighbours(_ el: MapElement, in snap: MapSnapshot) -> [String] {
        guard let i = snap.elements.firstIndex(where: { $0.id == el.id }) else { return [] }
        return [i - 1, i + 1].map { j in snap.elements.indices.contains(j) ? key(snap.elements[j]) : "-" }
    }

    /// Role, label, near text and whether the label was inferred: what the gate judged of an element.
    static func key(_ el: MapElement) -> String {
        "\(el.role)|\(el.label ?? "")|\(el.near ?? "")|\(el.labelIsInferred)"
    }

    /// Security review H2: the live element still has the judged role, secure flag and label, the label
    /// computed exactly as the map computes it (MapReader.label: the cleaned, capped wire form).
    func same(_ node: AXNode, _ judged: MapJudged) -> Bool {
        let r = ax.read(node)
        guard r.status == .ok, r.role == judged.role, r.secure == judged.sensitive else { return false }
        let (label, inferred) = verifier.reader.label(node, r)
        guard label == judged.label, inferred == judged.inferred else { return false }
        var names: [AXNode: String?] = [:]
        return verifier.reader.near(node, &names) == judged.near  // the price or send words the gate read
    }

    /// § 10.5 steps 1-5: a stable frame, a clear point checked twice, then move / down / up.
    func click(
        _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot, _ passed: CuChecks.Passed, _ pid: Int32,
        _ timings: inout MapTimings
    ) -> InputReason? {
        let c0 = nowMs()
        guard let frame = stableFrame(el, judged) else { return .stale }
        guard let visible = (snap.visible ?? frame).intersection(frame) else { return .outOfRange }
        guard let (point, node) = clearPoint(visible, el.node, judged, pid) else {
            timings.checkMs = nowMs() - c0
            return .covered
        }
        timings.checkMs = nowMs() - c0
        let parent = ax.parent(node)
        return press(point, passed, pid) {
            // after the move, right before the down: still the judged element, and still the one at the point
            // (a hover overlay that appeared under the cursor never takes the click)
            guard same(node, judged), let f = ax.read(node).frame, f.contains(point.x, point.y) else {
                return false
            }
            let hit = hitAt(pid, point.x, point.y)
            return accepts(hit, node, parent) || twin(hit, judged, visible) == node
        }
    }

    /// Reads the frame until two reads agree (moved: wait 50 ms, again, at most 1 s); a changed label is stale.
    func stableFrame(_ el: MapElement, _ judged: MapJudged) -> AXRect? {
        var last = el.frame
        var waited = 0
        while true {
            let r = ax.read(el.node)
            guard r.status == .ok, let f = r.frame, f.isUsable else { return nil }
            if !same(el.node, judged) { return nil }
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
    func clearPoint(_ box: AXRect, _ target: AXNode, _ judged: MapJudged, _ pid: Int32) -> (
        InputPoint, AXNode
    )? {
        let fractions: [(Double, Double)] = [(0.5, 0.5), (0.25, 0.5), (0.75, 0.5), (0.5, 0.25), (0.5, 0.75)]
        // a link wrapped over two lines: its box centre can fall between the lines, where only a wrapper
        // answers and a click does nothing; first look for a point on the target's own text
        let own: [(Double, Double)] = fractions + [(0.15, 0.25), (0.15, 0.75)]
        let parent = ax.parent(target)
        func at(_ p: InputPoint, strict: Bool) -> AXNode? {
            let hit = hitAt(pid, p.x, p.y)
            if strict { return within(hit, target) ? target : nil }
            if accepts(hit, target, parent) { return target }
            return twin(hit, judged, box)
        }
        for (strict, list) in [(true, own), (false, fractions)] {
            for (fx, fy) in list {
                let p = InputPoint(x: box.x + box.width * fx, y: box.y + box.height * fy)
                guard let first = at(p, strict: strict) else { continue }
                world.sleepMs(Self.pointGapMs)
                if let second = at(p, strict: strict), second == first { return (p, second) }
            }
        }
        return nil
    }

    /// The hit is the target or one of its descendants (<= 4 levels: text inside a link).
    func within(_ hit: AXNode?, _ target: AXNode) -> Bool {
        var node = hit
        for _ in 0..<5 {
            guard let at = node else { return false }
            if at == target { return true }
            node = ax.parent(at)
        }
        return false
    }

    /// A re-rendered copy of the target answering at the point: the hit (or one of its two parents) with the
    /// judged role and label (as the map computes them) and a frame within 4 points of the target's.
    func twin(_ hit: AXNode?, _ judged: MapJudged, _ box: AXRect) -> AXNode? {
        var node = hit
        var below: [AXNode] = []
        for _ in 0..<3 {
            guard let at = node else { return nil }
            let r = ax.read(at)
            if r.status == .ok, let f = r.frame,
                f.intersection(box).map({ $0.close(to: box, within: 4) }) == true,
                same(at, judged)
            {
                // re-check MEDIUM: a hit below the twin must be no control of its own (readable, no AXPress)
                let inert = below.allSatisfy { n in ax.actions(n).map { !$0.contains("AXPress") } ?? false }
                return inert ? at : nil
            }
            below.append(at)
            node = ax.parent(at)
        }
        return nil
    }

    /// The raw hit-test answer is the target, one of its descendants (≤ 4 levels: text inside a link), or one
    /// of its ancestors (≤ 4 levels) that lists no AXPress of its own and whose frame holds the target's
    /// (Chromium often answers with a wrapper). No answer, or anything else, is not the target.
    func accepts(_ hit: AXNode?, _ target: AXNode, _ parent: AXNode?) -> Bool {
        guard let hit else { return false }
        if hit == target { return true }
        var up = ax.parent(hit)
        for _ in 0..<4 {
            guard let at = up else { break }
            if at == target { return true }
            up = ax.parent(at)
        }
        guard let targetFrame = ax.read(target).frame else { return false }
        var above = parent
        for _ in 0..<4 {
            guard let at = above else { return false }
            if at == hit {
                let r = ax.read(at)
                // re-check HIGH: actions that can't be read count as clickable (fail closed)
                guard r.status == .ok, let f = r.frame, let names = ax.actions(at), !names.contains("AXPress")
                else {
                    return false
                }
                return f.x <= targetFrame.x + 0.5 && f.y <= targetFrame.y + 0.5
                    && f.x + f.width >= targetFrame.x + targetFrame.width - 0.5
                    && f.y + f.height >= targetFrame.y + targetFrame.height - 0.5
            }
            above = ax.parent(at)
        }
        return false
    }

    /// Move, ~15 ms, down, ~15 ms, up (click state 1), each behind the user-input and own-window checks.
    func press(_ point: InputPoint, _ passed: CuChecks.Passed, _ pid: Int32, still: () -> Bool)
        -> InputReason?
    {
        if let refusal = input.held(passed) { return refusal }
        if world.ownCover(point) == .blocking { return .busy }
        // 2026-12-25: another app's window that takes the click is on top: `covered`, not `stale`
        let owner = world.appAt(point)
        guard owner?.pid == pid else { return owner == nil ? .stale : .covered }
        _ = world.warp(point)
        if world.ownCover(point) == .passThrough { world.sleepMs(CuInput.ownSettleMs) }
        guard world.ownCover(point) == OwnWindows.Cover.none else { return .busy }
        guard input.posted(input.ledger.motion(.move, at: point, pid: pid)) else { return .failed }
        world.sleepMs(Self.eventGapMs)
        if let refusal = input.held(passed) { return refusal }
        // the element changed under the pointer, or the re-check took too long to still hold: nothing goes down
        let s0 = nowMs()
        if !still() || nowMs() - s0 > Self.stillMaxMs { return .stale }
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
        _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot, _ passed: CuChecks.Passed, _ pid: Int32,
        _ timings: inout MapTimings
    ) -> InputReason? {
        let app = ax.application(pid: pid)
        if holdsFocus(ax.focused(app), el.node) { return nil }
        if let refusal = click(el, judged, snap, passed, pid, &timings) { return refusal }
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
    func type(_ text: String?, _ el: MapElement, _ judged: MapJudged, _ passed: CuChecks.Passed, _ pid: Int32)
        -> InputReason?
    {
        guard let text, !text.isEmpty, !text.contains(where: \.isNewline) else { return .unsupported }
        if world.secureInputOn() { return .secureField }
        if let refusal = still(el, judged, pid) { return refusal }
        if MapRoles.text.contains(el.role), let refusal = key("cmd+a", passed, pid) { return refusal }
        for chunk in Self.chunks(text) {
            if let refusal = input.held(passed) { return refusal }
            if let refusal = still(el, judged, pid) { return refusal }  // the judged field, still focused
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

    /// Right before keys go to a field: it is still the judged element and it still has the focus.
    func still(_ el: MapElement, _ judged: MapJudged, _ pid: Int32) -> InputReason? {
        guard same(el.node, judged) else { return .stale }
        return holdsFocus(ax.focused(ax.application(pid: pid)), el.node) ? nil : .stale
    }

    /// A key on the judged field (re-checked first).
    func keyOn(
        _ el: MapElement, _ judged: MapJudged, _ text: String?, _ passed: CuChecks.Passed, _ pid: Int32
    )
        -> InputReason?
    {
        if let refusal = still(el, judged, pid) { return refusal }
        return key(text, passed, pid)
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
