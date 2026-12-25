import Foundation
import HCAccess
import HCInput

/// One element of the hit chain: the element, its role and label (security pass HIGH 1).
public struct CuLink: Sendable, Equatable {
    public var node: AXNode
    public var role: String?
    public var label: String?
    /// 2026-12-25: an unlabelled group with no AXPress of its own (CuControl.passes) and its frame: a wrapper a
    /// hover swaps in (a video preview over a thumbnail) is no control of its own.
    public var inert: Bool
    public var frame: AXRect?

    public init(node: AXNode, role: String?, label: String?, inert: Bool = false, frame: AXRect? = nil) {
        self.node = node
        self.role = role
        self.label = label
        self.inert = inert
        self.frame = frame
    }
}

/// click-identity (ADR 0082): the pre-post check finds the element the gate judged again by its identity, not
/// by its exact fingerprint (a hover effect, a list still loading or an enabled-state change moved the integer
/// frame and made every such click `stale`).
///
/// Pointer members, in order, polled up to `waitMs` (the element may still be appearing):
/// - (a) the very AX element the hit-test judged (`CFEqual`, through `AXNode` equality) is under the point
///   (the hit element, or an ancestor with only passive elements between: `under`), with its role, label, page host and modal container unchanged;
///   a click may follow it to its current frame centre when it moved at most `nearPt` (and it is under that
///   centre);
/// - (b) else exactly one element of the same parent instance and window with the same role, the same non-empty
///   label (or the judged one plus one `gainable` word: "Send" → "Send message"), page host
///   and modal container, whose current frame lies within `nearPt` of the judged frame (security pass HIGH 2),
///   and which is under the point it will be posted at (clicks may post at its centre when the point left it);
/// - two such candidates are ambiguous and refuse at once; nothing found by the deadline refuses.
/// Never another role or label; never another window, site or parent. Typing: the focused element by (a), or
/// by role + non-empty label + window + host + container + parent instance; keys by (a) only.
public enum CuIdentity {
    public static let nearPt = 20.0
    public static let waitMs = 500
    public static let stepMs = 50

    enum Attempt: Equatable {
        case found(InputPoint)
        case ambiguous
        case missing
    }

    /// Where to post a pointer member for `judged`, or nil (`stale`).
    static func locate(_ judged: CuElement, pid: Int32, point: InputPoint, move: Bool, world: CuWorld)
        -> InputPoint?
    {
        var waited = 0
        while true {
            switch attempt(judged, pid: pid, point: point, move: move, world: world) {
            case .found(let at): return at
            case .ambiguous: return nil
            case .missing: break
            }
            if waited >= waitMs { return nil }
            world.sleepMs(stepMs)
            waited += stepMs
        }
    }

    static func attempt(_ judged: CuElement, pid: Int32, point: InputPoint, move: Bool, world: CuWorld)
        -> Attempt
    {
        let found = world.candidates(pid, judged)
        let chain = world.chain(pid, point)
        // (a) the same element: only it may be clicked while it exists (a twin never stands in for it)
        if let node = judged.node, let same = found.first(where: { $0.node == node }) {
            guard sameFacts(judged, same) else { return .missing }
            if under(node, chain, inside: judged.inside) { return .found(point) }
            guard move, let frame = same.frame, let old = judged.frame, near(frame, old, twin: false) else {
                return .missing
            }
            let centre = InputPoint(x: frame.x + frame.width / 2, y: frame.y + frame.height / 2)
            return under(node, world.chain(pid, centre), inside: judged.inside) ? .found(centre) : .missing
        }
        // (b) one twin: same parent instance, within `nearPt` of the judged frame
        let twins = found.filter { $0.node != nil && $0.node != judged.node && twin(judged, $0) }
        guard twins.count <= 1 else { return .ambiguous }
        guard let one = twins.first, let node = one.node, let frame = one.frame else { return .missing }
        if contains(frame, point) { return under(node, chain) ? .found(point) : .missing }
        guard move else { return .missing }
        let centre = InputPoint(x: frame.x + frame.width / 2, y: frame.y + frame.height / 2)
        return under(node, world.chain(pid, centre)) ? .found(centre) : .missing
    }

    /// Security pass HIGH 1: elements that may sit between the hit and the judged element (text, an image,
    /// an unlabelled group). Any other one (a button, link, menu item, check box, field, pop-up...) revealed
    /// inside the judged element is a different control: never clicked through.
    static let passive: Set<String> = ["AXStaticText", "AXImage"]

    /// `node` is the deepest element at the point, or every element above it in `chain` is passive or was
    /// already inside the judged control when it was judged (`inside`, CFEqual).
    static func under(_ node: AXNode, _ chain: [CuLink], inside: [AXNode] = []) -> Bool {
        guard let at = chain.firstIndex(where: { $0.node == node }) else { return false }
        // re-check (borderline HIGH 1): an unlabelled group can be a clickable `<div onclick>` (a hover trash
        // icon); only text and images count as passive, so any container between them refuses (fails safe),
        // unless it was part of the control at judge time (2026-12-25: a link's own wrapper divs)
        let control = chain[at].frame
        return chain[..<at].allSatisfy { link in
            passive.contains(link.role ?? "") || inside.contains(link.node) || covers(link, control)
        }
    }

    /// 2026-12-25 (live: hover swapped a thumbnail's wrappers, every click was stale): an inert wrapper that
    /// appeared since the judgement passes when it covers at least half the control (a preview over the
    /// thumbnail); a small one (a hover trash icon, possibly a native view with its own mouse handling) refuses.
    static func covers(_ link: CuLink, _ control: AXRect?) -> Bool {
        guard link.inert, let f = link.frame, let c = control, c.width > 0, c.height > 0 else { return false }
        let w = max(0, min(f.x + f.width, c.x + c.width) - max(f.x, c.x))
        let h = max(0, min(f.y + f.height, c.y + c.height) - max(f.y, c.y))
        return w * h >= 0.5 * c.width * c.height
    }

    /// The focused element is the one judged: (a) the same element with its facts unchanged, or (b, text only)
    /// the same role, non-empty label, window, host, container and parent instance (security pass HIGH 3: a
    /// second compose pane's identical field never matches). Keys take (a) only. Polled up to `waitMs`.
    static func focusMatches(_ judged: CuElement, pid: Int32, keys: Bool, world: CuWorld) -> (
        Bool, CuElement?
    ) {
        var waited = 0
        while true {
            let focus = world.focused(pid)
            if let focus, sameFocus(judged, focus, keys: keys) { return (true, focus) }
            if waited >= waitMs { return (false, focus) }
            world.sleepMs(stepMs)
            waited += stepMs
        }
    }

    static func sameFocus(_ judged: CuElement, _ now: CuElement, keys: Bool) -> Bool {
        if let node = judged.node, now.node == node { return sameFacts(judged, now) }
        return !keys && sameKind(judged, now) && sameParent(judged, now)
    }

    /// Same role, label (`labelsMatch`; both may be empty), host and modal container; the window too when both
    /// are known.
    static func sameFacts(_ judged: CuElement, _ now: CuElement) -> Bool {
        guard judged.role == now.role, labelsMatch(judged.label, now.label), judged.site == now.site,
            judged.ancestry?.container == now.ancestry?.container
        else { return false }
        if let a = judged.window, let b = now.window { return a == b }
        return true
    }

    /// (b)'s identity: same role, the same non-empty label, the same known window, host and container.
    static func sameKind(_ judged: CuElement, _ now: CuElement) -> Bool {
        guard let window = judged.window, now.window == window, nonEmpty(judged.label) else { return false }
        return judged.role != nil && sameFacts(judged, now)
    }

    static func sameParent(_ judged: CuElement, _ now: CuElement) -> Bool {
        guard let parent = judged.parent else { return false }
        return now.parent == parent
    }

    /// Security pass HIGH 2: a twin is in the same parent instance (its row, its pane), within `nearPt` of the
    /// judged frame, with the same nearby label when one was read; containing the point is not enough.
    static func twin(_ judged: CuElement, _ now: CuElement) -> Bool {
        guard sameKind(judged, now), sameParent(judged, now), let frame = now.frame, let old = judged.frame,
            near(frame, old, twin: true)
        else { return false }
        return !nonEmpty(judged.near) || clean(judged.near) == clean(now.near)
    }

    /// Security pass HIGH 4: the only words a label may gain ("Send" → "Send message"); never lose one.
    public static let gainable: Set<String> = ["message", "email", "reply", "comment", "chat"]
    /// The labels that may gain one of those words (send-class only).
    public static let gainableBases: Set<String> = ["send", "reply", "post", "comment"]

    /// The judged label still names the control: equal (ignoring case and outer spaces), or the judged one
    /// plus one word from `gainable`. One direction only; no digit, currency, price or other word passes.
    public static func labelsMatch(_ judged: String?, _ now: String?) -> Bool {
        let was = clean(judged)
        let isNow = clean(now)
        if was == isNow { return true }
        guard !was.isEmpty, isNow.hasPrefix(was + " ") else { return false }
        // re-check MEDIUM: only send-class labels may gain a word ("Delete" → "Delete chat" escalates scope)
        guard gainableBases.contains(was) else { return false }
        return gainable.contains(String(isNow.dropFirst(was.count + 1)))
    }

    static func clean(_ text: String?) -> String {
        (text ?? "").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    }

    static func nonEmpty(_ text: String?) -> Bool {
        guard let text else { return false }
        return !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    static func usable(_ r: AXRect) -> Bool {
        [r.x, r.y, r.width, r.height].allSatisfy { $0.isFinite && abs($0) < 1e6 } && r.width >= 0
            && r.height >= 0
    }

    static func contains(_ r: AXRect, _ p: InputPoint) -> Bool {
        usable(r) && p.x >= r.x && p.x <= r.x + r.width && p.y >= r.y && p.y <= r.y + r.height
    }

    /// Every edge within `nearPt` of the judged frame's.
    static func near(_ a: AXRect, _ b: AXRect, twin: Bool) -> Bool {
        guard usable(a), usable(b) else { return false }
        // re-check MEDIUM: a twin (another element) never as far as the next row in a tight list: half the
        // judged element's size; the same element (CFEqual) may move the full `nearPt`
        let dx = twin ? min(nearPt, max(1, b.width / 2)) : nearPt
        let dy = twin ? min(nearPt, max(1, b.height / 2)) : nearPt
        return abs(a.x - b.x) <= dx && abs(a.y - b.y) <= dy
            && abs((a.x + a.width) - (b.x + b.width)) <= dx
            && abs((a.y + a.height) - (b.y + b.height)) <= dy
    }
}

/// The elements this client's hit-tests judged, by the fingerprint each answered with (the `input` names that
/// fingerprint, under the gate's ticket). Kept per pid and owner; newest wins; bounded.
public final class CuJudged: @unchecked Sendable {
    public static let capacity = 32

    public struct Entry: Sendable, Equatable {
        public let pid: Int32
        public let owner: String?
        public let element: CuElement
    }

    private let lock = NSLock()
    private var entries: [(String, Entry)] = []

    public init() {}

    public func add(_ fingerprint: String, _ entry: Entry) {
        lock.withLock {
            entries.removeAll { $0.0 == fingerprint }
            entries.append((fingerprint, entry))
            if entries.count > Self.capacity { entries.removeFirst(entries.count - Self.capacity) }
        }
    }

    public func get(_ fingerprint: String) -> Entry? {
        lock.withLock { entries.last { $0.0 == fingerprint }?.1 }
    }
}
