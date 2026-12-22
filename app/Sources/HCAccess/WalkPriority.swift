// Row priority under the cap (chrome-task; web-act): each window's web content after that window's native
// rows, windows in order (frontmost first), the focused row never cut, and the per-window default-button
// seal across the deferred pass (F186 Rev 4). No backend call is made here except through the walk's visits.

/// F186 Rev 4, per root window: its walk saw a SwiftUI hosting view, or a part of it ended stopped or cut.
struct WindowFacts {
    var hosting = false
    var cut = false
}

/// A web area whose children wait for the native parts of every window, with the context they get.
struct DeferredWeb {
    let node: AXNode
    let depth: Int
    let viewport: WalkFrame?
    var siblings: SiblingContext
    let rowIndex: Int?
    let window: Int
}

extension WalkSession {
    /// The deferred pass of the window just walked: each web area's children in the order found. Web areas
    /// nested inside are walked in place. A web area row's child text is gathered after its children
    /// (a no-op today: `AXWebArea` is not row-like, and rows after it are no longer only its subtree).
    /// Deferring is on again afterwards, for the next window.
    mutating func walkDeferredWeb() {
        deferring = false
        defer {
            deferred.removeAll()
            deferring = true
        }
        for var entry in deferred {
            windowIndex = entry.window
            if !stopped {
                walkChildren(
                    of: entry.node, role: AXRoles.webArea, depth: entry.depth, viewport: entry.viewport,
                    siblings: &entry.siblings)
                if let rowIndex = entry.rowIndex { gatherChildText(forRowAt: rowIndex) }
            }
            endWindowPart()
        }
    }

    /// A root window's walk begins: its facts start clean and its rows are counted as its own.
    mutating func beginWindow() {
        windowIndex = windowFacts.count
        windowFacts.append(WindowFacts())
    }

    /// A part of the current window's walk (its native walk, or one deferred web area) ended: stopped or
    /// cut so far marks the window cut. Its last part decides, as when the window was walked in one go.
    mutating func endWindowPart() {
        guard let windowIndex else { return }
        if stopped || result.truncated { windowFacts[windowIndex].cut = true }
    }

    /// F186 Rev 4: a root window whose walk saw a SwiftUI hosting view, stopped or was cut has an unknown
    /// default-button fact on every one of its rows, deferred web rows included (a search Return there stays
    /// a send).
    mutating func sealWindowDefaultButtons() {
        for index in result.rows.indices {
            let window = rowWindows[index]
            guard window < 0 || windowFacts[window].hosting || windowFacts[window].cut else { continue }
            result.rows[index].windowDefaultButton = nil
        }
    }

    /// Whether this node may have a row under the cap. While the focused element has no row, other rows fill
    /// at most `maxRows - 1`; reaching that marks the walk cut and leaves room for the focused row alone.
    /// Without a focused element (or once its row is out) the walk stops at `maxRows`, as before.
    mutating func mayEmitRow(_ node: AXNode) -> Bool {
        guard result.rows.count < limits.maxRows else {
            truncate(.cap, stop: true)
            return false
        }
        guard let appFocused, !focusEmitted, node != appFocused else { return true }
        guard result.rows.count >= limits.maxRows - 1 else { return true }
        focusOnly = true
        truncate(.cap)
        return false
    }

    /// An emitted unlabelled, valueless, non-secure row or cell takes its child text after its subtree.
    func awaitsChildText(_ row: WalkRow) -> Bool {
        FingerprintInput.rowLikeRoles.contains(row.role) && !row.secure && row.label == nil
            && row.value == nil
    }
}
