import Foundation
import HCProtocol

/// ADR 0082 ("nothing changed" honesty): one cheap accessibility snapshot of the front window, before a pointer
/// or key step is posted and again while it settles. Never a value: the front app, the focused element's
/// identity, the window title, and the count and digest of the first `CuChange.nodes` elements' role, label,
/// frame and character count. 2026-12-26 (editing): also the focused element's caret, its selected range
/// ("location,length") and character count, so a click or key that only moves the caret or the focus inside
/// a text field or document counts as a change (it is progress: the next step types there).
public struct CuSnapshot: Equatable, Sendable {
    public var front: Int32?
    public var title: String?
    public var focus: Int?
    public var count: Int
    public var digest: Int
    /// The focused element's selected text range and character count ("12,0/40"), never its text; nil when
    /// it has none (not a text element) or is secure.
    public var caret: String?

    public init(front: Int32?, title: String?, focus: Int?, count: Int, digest: Int, caret: String? = nil) {
        self.front = front
        self.title = title
        self.focus = focus
        self.count = count
        self.digest = digest
        self.caret = caret
    }
}

public enum CuChange {
    public static let nodes = 200
    public static let capMs = 1500
    public static let stepMs = 80
    /// The steps measured: clicks, drags, scrolls and keys (typing, pasting and a move report null).
    public static let measured: Set<CuMember> = [
        .leftClick, .rightClick, .middleClick, .doubleClick, .tripleClick, .leftClickDrag, .scroll, .key,
        .holdKey,
    ]

    /// After the step: true at the first snapshot that differs from `before`, false when none did within
    /// `capMs`, nil when nothing could be read (or `stopped` turned true).
    static func watch(
        before: CuSnapshot?, read: () -> CuSnapshot?, sleepMs: (Int) -> Void, stopped: () -> Bool
    ) -> Bool? {
        guard let before else { return nil }
        var waited = 0
        var readable = false
        while waited < capMs {
            sleepMs(stepMs)
            waited += stepMs
            if stopped() { return nil }
            guard let now = read() else { continue }
            readable = true
            if now != before { return true }
        }
        return readable ? false : nil
    }
}
