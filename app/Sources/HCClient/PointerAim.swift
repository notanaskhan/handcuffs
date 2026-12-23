import Foundation
import HCAccess
import HCInput
import HCProtocol
import HCReach

/// pointer-click (ADR 0071): where a real-pointer click may land, as pure functions over facts the seam read.
/// Nothing here reads the OS or posts anything.
/// - `point`: the centre of the element's visible part: its AX frame clipped to its window's AX frame (when
///   known) and to the display holding most of it. Nil for a frame that isn't finite, is huge, has no area or
///   has no visible part of at least `minSide` points on a side (hidden, zero-size, off screen).
/// - `clear`: the first on-screen window under the point, front to back, belongs to the target's pid. Our own
///   character cursor (F069's overlay: our pid, the status-bar layer, at most `cursorMax` a side, click-through)
///   is looked through; any other window of ours (a card, the task bar) or of another app on top refuses. No
///   window under the point refuses too (fail closed).
/// - `related` (security pass HIGH): the AX hit-test's element is the target, or inside it (the target is one of
///   its first `insideDepth` ancestors) with every node from the hit up to (not including) the target inert
///   (`inertRoles`, no AXPress): the click can never land on a nested control the gate did not judge. Never an
///   ancestor of the target.
public enum PointerAim {
    public static let minSide = 2.0
    public static let maxCoordinate = 100_000.0
    /// F069's overlay window: `OverlayPanel.windowLevel` (.statusBar, CGWindowLevel 25), `AgentCursorView` 72 pt.
    public static let overlayLayer = 25
    public static let cursorMax = 96
    public static let insideDepth = 12
    /// What a click may pass through on its way to the judged target: text, images and plain groups.
    public static let inertRoles: Set<String> = ["AXStaticText", "AXImage", "AXGroup"]

    public static func point(element: AXRect, window: AXRect?, displays: [Rect]) -> InputPoint? {
        guard var visible = rect(element) else { return nil }
        if let window {
            guard let frame = rect(window), let clipped = intersect(visible, frame) else { return nil }
            visible = clipped
        }
        let screens = displays.compactMap {
            rect(AXRect(x: Double($0.x), y: Double($0.y), width: Double($0.w), height: Double($0.h)))
        }
        let best = screens.compactMap { intersect(visible, $0) }.max { area($0) < area($1) }
        guard let shown = best, shown.width >= minSide, shown.height >= minSide else { return nil }
        return InputPoint(
            x: (shown.x + shown.width / 2).rounded(.down), y: (shown.y + shown.height / 2).rounded(.down))
    }

    public static func clear(at point: InputPoint, pid: Int32, windows: [WindowFacts]?, own: Set<Int32>)
        -> Bool
    {
        guard let windows else { return false }
        for window in windows where window.onScreen && contains(window.bounds, point) {
            if own.contains(window.ownerPID), window.layer == overlayLayer, window.bounds.w <= cursorMax,
                window.bounds.h <= cursorMax
            {
                continue  // our click-through character cursor, gliding to this very point
            }
            return window.ownerPID == pid
        }
        return false
    }

    public static func related(
        _ hit: AXNode?, _ target: AXNode, parent: (AXNode) -> AXNode?, inert: (AXNode) -> Bool
    ) -> Bool {
        guard var node = hit else { return false }
        for _ in 0...insideDepth {
            if node == target { return true }
            guard inert(node), let up = parent(node) else { return false }
            node = up
        }
        return false
    }

    /// An inert node: one of `inertRoles` that offers no AXPress (role and action names as read; nil fails).
    public static func inert(role: String?, actions: [String]?) -> Bool {
        guard let role, inertRoles.contains(role), let actions else { return false }
        return !actions.contains("AXPress")
    }

    static func contains(_ bounds: Rect, _ point: InputPoint) -> Bool {
        point.x >= Double(bounds.x) && point.x < Double(bounds.x) + Double(bounds.w)
            && point.y >= Double(bounds.y)
            && point.y < Double(bounds.y) + Double(bounds.h)
    }

    private static func rect(_ frame: AXRect) -> AXRect? {
        let values = [frame.x, frame.y, frame.width, frame.height]
        guard values.allSatisfy({ $0.isFinite && abs($0) <= maxCoordinate }), frame.width > 0,
            frame.height > 0
        else { return nil }
        return frame
    }

    private static func intersect(_ a: AXRect, _ b: AXRect) -> AXRect? {
        let x = max(a.x, b.x)
        let y = max(a.y, b.y)
        let right = min(a.x + a.width, b.x + b.width)
        let bottom = min(a.y + a.height, b.y + b.height)
        guard right > x, bottom > y else { return nil }
        return AXRect(x: x, y: y, width: right - x, height: bottom - y)
    }

    private static func area(_ r: AXRect) -> Double { r.width * r.height }
}
