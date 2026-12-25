import Foundation
import HCAccess
import HCProtocol

/// Live map verifier (docs/engine/plan.md § 10.6): the facts saved right before an action, and the judgement
/// of what changed after it. Never trusts a return code.
public struct MapFacts: Equatable, Sendable {
    public var url: String?
    public var title: String?
    public var windows: Int
    public var focused: AXNode?
    public var frame: AXRect?
    public var enabled: Bool?
    public var selected: Bool?
    public var expanded: Bool?
    public var label: String?
    /// Whether the target's value contains the expected text (`text` effects only; the value stays local).
    public var hasText: Bool
    public var fingerprint: UInt64?
    public var count: Int?
    public var loading: Bool
    /// v1.28: an in-process digest of the target's value (`text` effects only; the value stays local) and
    /// whether it is exactly the expected text: retyping over a field that already contained the text counts
    /// once the value changed or reads exactly the text.
    public var valueDigest: Int? = nil
    public var textExact: Bool = false
}

public struct MapVerifier: Sendable {
    public static let noEffectMs = 800
    public static let pageMs = 10_000
    public static let otherMs = 1_500
    public static let pollMs = 100

    let ax: any MapAX
    let reader: MapReader

    /// The facts now, for `target` in `snap`. `text`: the text a `type` expects to see in the field.
    func facts(_ snap: MapSnapshot, _ target: MapElement, text: String?) -> MapFacts {
        let app = ax.application(pid: snap.pid)
        let window = ax.focusedWindow(app).map { ax.read($0) }
        let windows = (ax.children(app, max: 32) ?? []).filter { ax.read($0).role == "AXWindow" }.count
        let area = snap.area.map { ax.read($0) }
        let t = ax.read(target.node)
        var hasText = false
        var digest: Int?
        var exact = false
        if let text, t.status == .ok, !t.secure, let v = ax.value(target.node, max: 4000) {
            hasText = v.localizedCaseInsensitiveContains(text)
            digest = v.hashValue
            exact = MapForms.same(v, text)
        }
        var selected = t.selected
        if t.status == .ok, let role = t.role, MapRoles.stateValued.contains(role),
            let v = ax.value(target.node, max: 4)
        {
            selected = v == "1" || v == "true"  // a checkbox's or switch's value is its state
        }
        let loading = snap.area.flatMap { ax.loadingProgress($0) }.map { $0 < 1 } ?? false
        var fp: UInt64?
        var count: Int?
        if let area = snap.area, let nodes = reader.controls(area, visible: snap.visible),
            let read = reader.elements(nodes)
        {
            fp = MapFingerprint.of(read)
            count = read.count
        }
        return MapFacts(
            url: area?.status == .ok ? area?.url : nil, title: window?.title, windows: windows,
            focused: ax.focused(app), frame: t.status == .ok ? t.frame : nil, enabled: t.enabled,
            selected: selected, expanded: t.expanded, label: t.title ?? t.description, hasText: hasText,
            fingerprint: fp, count: count, loading: loading, valueDigest: digest, textExact: exact)
    }

    /// What changed between two fact sets, strongest first. The focus moving onto the clicked element itself is
    /// what any click does in a browser: it doesn't count (else a dead button would never be `noEffect`).
    static func changes(_ a: MapFacts, _ b: MapFacts, target: AXNode? = nil) -> [MapEffect] {
        var out: [MapEffect] = []
        if a.url != b.url { out.append(.address) }
        if a.title != b.title { out.append(.title) }
        if b.windows > a.windows { out.append(.window) }
        if let ca = a.count, let cb = b.count, cb > ca { out.append(.dialog) }
        if a.selected != b.selected || a.expanded != b.expanded || a.enabled != b.enabled
            || a.label != b.label
        {
            out.append(.control)
        }
        if b.hasText, !a.hasText || a.valueDigest != b.valueDigest || b.textExact { out.append(.text) }
        if a.focused != b.focused, b.focused == nil || b.focused != target { out.append(.focus) }
        if a.fingerprint != b.fingerprint || a.frame != b.frame { out.append(.layout) }
        return out
    }

    /// The effects that confirm each expectation (§ 10.6's table).
    static func confirms(_ expected: MapExpected, _ seen: [MapEffect]) -> MapEffect? {
        let wanted: [MapEffect] =
            switch expected {
            case .page: [.address, .title, .window]
            case .menu: [.window, .dialog, .control]
            case .control: [.control]
            case .text: [.text]
            case .search: [.address, .title, .layout]
            case .scroll: [.layout]
            case .any: [.address, .title, .window, .dialog, .control, .text, .focus, .layout]
            }
        return seen.first { wanted.contains($0) }
    }

    /// Polls after the action: `confirmed` on the expected effect; `noEffect` when nothing changed for 800 ms;
    /// otherwise `uncertain` at the deadline (10 s for a page while it loads, else 1.5 s). `halted`: a stop or
    /// the user's input ends the wait (uncertain).
    func judge(
        _ expected: MapExpected, before: MapFacts, target: AXNode?, now: () -> MapFacts,
        sleepMs: (Int) -> Void,
        halted: () -> Bool
    ) -> (MapActOutcome, MapEffect, Int) {
        var waited = 0
        var lastFP = before.fingerprint
        var steady = 0
        while true {
            sleepMs(Self.pollMs)
            waited += Self.pollMs
            let after = now()
            let seen = Self.changes(before, after, target: target)
            if let effect = Self.confirms(expected, seen) { return (.confirmed, effect, waited) }
            if halted() { return (.uncertain, seen.first ?? .none, waited) }
            if seen.isEmpty, waited >= Self.noEffectMs { return (.noEffect, .none, waited) }
            steady = after.fingerprint == lastFP ? steady + Self.pollMs : 0
            lastFP = after.fingerprint
            let deadline = expected == .page ? Self.pageMs : Self.otherMs
            // a page that stopped loading and changing for 1.5 s won't navigate any more
            let settled = expected == .page && !after.loading && steady >= Self.otherMs
            if waited >= deadline || settled {
                if halted() { return (.uncertain, seen.first ?? .none, waited) }  // a stop is never noEffect
                return (seen.isEmpty ? .noEffect : .uncertain, seen.first ?? .none, waited)
            }
        }
    }
}
