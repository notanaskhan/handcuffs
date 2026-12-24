import Foundation
import HCAccess
import HCInput

/// click-identity (ADR 0082): the pre-post check finds the element the gate judged again by its identity, not
/// by its exact fingerprint (a hover effect, a list still loading or an enabled-state change moved the integer
/// frame and made every such click `stale`).
///
/// Pointer members, in order, polled up to `waitMs` (the element may still be appearing):
/// - (a) the very AX element the hit-test judged (`CFEqual`, through `AXNode` equality) is under the point
///   (the hit element or one of its ancestors), with its role, label, page host and modal container unchanged;
///   a click may follow it to its current frame centre when it moved at most `nearPt` (and it is under that
///   centre);
/// - (b) else exactly one element of the same window with the same role, the same non-empty label (or the same
///   plus a short suffix without an action word, `labelsMatch`: an enabled "Send" that became "Send message"), page host
///   and modal container, whose current frame contains the point or lies within `nearPt` of the judged frame,
///   and which is under the point it will be posted at (clicks may post at its centre when the point left it);
/// - two such candidates are ambiguous and refuse at once; nothing found by the deadline refuses.
/// Never another role or label; never another window or site. Typing and keys: the focused element, by (a)
/// or by role + non-empty label + window + host + container (its frame is ignored).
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
            if chain.contains(node) { return .found(point) }
            guard move, let frame = same.frame, let old = judged.frame, near(frame, old) else {
                return .missing
            }
            let centre = InputPoint(x: frame.x + frame.width / 2, y: frame.y + frame.height / 2)
            return world.chain(pid, centre).contains(node) ? .found(centre) : .missing
        }
        // (b) one twin of the same window and site
        let twins = found.filter {
            $0.node != nil && $0.node != judged.node && twin(judged, $0, point: point)
        }
        guard twins.count <= 1 else { return .ambiguous }
        guard let one = twins.first, let node = one.node, let frame = one.frame else { return .missing }
        if contains(frame, point) { return chain.contains(node) ? .found(point) : .missing }
        guard move else { return .missing }
        let centre = InputPoint(x: frame.x + frame.width / 2, y: frame.y + frame.height / 2)
        return world.chain(pid, centre).contains(node) ? .found(centre) : .missing
    }

    /// The focused element is the one judged: (a) the same element with its facts unchanged, or (b) the same
    /// role, non-empty label, window, host and container. Polled up to `waitMs`. Returns the focus read last.
    static func focusMatches(_ judged: CuElement, pid: Int32, world: CuWorld) -> (Bool, CuElement?) {
        var waited = 0
        while true {
            let focus = world.focused(pid)
            if let focus, sameFocus(judged, focus) { return (true, focus) }
            if waited >= waitMs { return (false, focus) }
            world.sleepMs(stepMs)
            waited += stepMs
        }
    }

    static func sameFocus(_ judged: CuElement, _ now: CuElement) -> Bool {
        if let node = judged.node, now.node == node { return sameFacts(judged, now) }
        return sameKind(judged, now) && nonEmpty(judged.label)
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

    static func twin(_ judged: CuElement, _ now: CuElement, point: InputPoint) -> Bool {
        guard sameKind(judged, now), let frame = now.frame else { return false }
        if contains(frame, point) { return true }
        guard let old = judged.frame else { return false }
        return near(frame, old)
    }

    /// The longest suffix a label may gain or lose and still name the same control ("Send" → "Send message").
    public static let suffixMax = 24
    /// Words that name another action: a label that gains or loses one of them is never the same control.
    static let actionWords: Set<String> = [
        "delete", "remove", "discard", "cancel", "stop", "undo", "trash", "block", "report", "unsubscribe",
        "leave", "archive", "buy", "pay", "purchase", "order", "confirm", "close", "reject", "decline",
        "unfollow", "erase", "reset", "revoke", "all",
    ]

    /// Labels of the same control: equal (ignoring case and outer spaces), or one is the other plus a short
    /// suffix at a word boundary (an enabled Send button that became "Send message") with no action word in it.
    public static func labelsMatch(_ a: String?, _ b: String?) -> Bool {
        let x = clean(a)
        let y = clean(b)
        if x == y { return true }
        guard !x.isEmpty, !y.isEmpty else { return false }
        let (short, long) = x.count < y.count ? (x, y) : (y, x)
        guard long.hasPrefix(short) else { return false }
        let rest = long.dropFirst(short.count)
        guard let first = rest.first, !first.isLetter, !first.isNumber, rest.count <= suffixMax else {
            return false
        }
        let words = rest.split { !$0.isLetter }.map(String.init)
        return !words.contains { actionWords.contains($0) }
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
    static func near(_ a: AXRect, _ b: AXRect) -> Bool {
        guard usable(a), usable(b) else { return false }
        return abs(a.x - b.x) <= nearPt && abs(a.y - b.y) <= nearPt
            && abs((a.x + a.width) - (b.x + b.width)) <= nearPt
            && abs((a.y + a.height) - (b.y + b.height)) <= nearPt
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
