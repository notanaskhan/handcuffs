import Foundation

/// sys-controls (ADR 0078): a rectangle in global top-left points (Accessibility's and Core Graphics' space:
/// origin at the main display's top-left, y down).
public struct CuRect: Sendable, Equatable {
    public var x: Double
    public var y: Double
    public var w: Double
    public var h: Double

    public init(x: Double, y: Double, w: Double, h: Double) {
        self.x = x
        self.y = y
        self.w = w
        self.h = h
    }

    var midX: Double { x + w / 2 }
    var midY: Double { y + h / 2 }

    func contains(x px: Double, y py: Double) -> Bool { px >= x && px < x + w && py >= y && py < y + h }

    func overlap(_ other: CuRect) -> Double {
        let dx = min(x + w, other.x + other.w) - max(x, other.x)
        let dy = min(y + h, other.y + other.h) - max(y, other.y)
        return dx > 0 && dy > 0 ? dx * dy : 0
    }
}

/// One display: its whole frame and its visible frame (no menu bar, no Dock), global top-left points.
public struct CuDisplay: Sendable, Equatable {
    public var frame: CuRect
    public var visible: CuRect

    public init(frame: CuRect, visible: CuRect) {
        self.frame = frame
        self.visible = visible
    }

    /// From NSScreen's Cocoa rectangles (origin at the main screen's bottom-left, y up).
    public static func fromCocoa(frame: CuRect, visible: CuRect, mainHeight: Double) -> CuDisplay {
        func flip(_ r: CuRect) -> CuRect { CuRect(x: r.x, y: mainHeight - (r.y + r.h), w: r.w, h: r.h) }
        return CuDisplay(frame: flip(frame), visible: flip(visible))
    }
}

/// The app's focused (else main) window: its frame and whether it is full screen (nil: unknown).
public struct CuWindowState: Sendable, Equatable {
    public var frame: CuRect
    public var fullScreen: Bool?

    public init(frame: CuRect, fullScreen: Bool?) {
        self.frame = frame
        self.fullScreen = fullScreen
    }
}

/// The `window` tool's closed actions (wire `args.text`).
public enum CuWindowMove: String, CaseIterable, Sendable {
    case fullScreen = "full_screen"
    case exitFullScreen = "exit_full_screen"
    case minimize
    case minimizeAll = "minimize_all"
    case tileLeft = "tile_left"
    case tileRight = "tile_right"
    case otherDisplay = "other_display"
}

/// Pure frame arithmetic for tiling and moving to another display.
enum CuWindowLayout {
    /// The display holding the window's centre, else the one it overlaps most, else the first; nil with none.
    static func display(for window: CuRect, in displays: [CuDisplay]) -> Int? {
        guard !displays.isEmpty else { return nil }
        if let i = displays.firstIndex(where: { $0.frame.contains(x: window.midX, y: window.midY) }) {
            return i
        }
        let best = displays.indices.max {
            displays[$0].frame.overlap(window) < displays[$1].frame.overlap(window)
        }
        return best.flatMap { displays[$0].frame.overlap(window) > 0 ? $0 : nil } ?? 0
    }

    /// The left or right half of the visible frame of the window's display.
    static func tile(left: Bool, _ window: CuRect, _ displays: [CuDisplay]) -> CuRect? {
        guard let i = display(for: window, in: displays) else { return nil }
        let v = displays[i].visible
        let half = (v.w / 2).rounded(.down)
        return CuRect(x: left ? v.x : v.x + v.w - half, y: v.y, w: half, h: v.h)
    }

    /// The window on the next display (in order, wrapping), its size kept when it fits (else the visible frame),
    /// at the same relative place in the visible frame. Nil with fewer than two displays.
    static func other(_ window: CuRect, _ displays: [CuDisplay]) -> CuRect? {
        guard displays.count > 1, let i = display(for: window, in: displays) else { return nil }
        let from = displays[i].visible
        let to = displays[(i + 1) % displays.count].visible
        let w = min(window.w, to.w)
        let h = min(window.h, to.h)
        func place(
            _ pos: Double, _ start: Double, _ span: Double, _ size: Double, _ toStart: Double,
            _ toSpan: Double,
            _ newSize: Double
        ) -> Double {
            let room = span - size
            let t = room > 0 ? min(1, max(0, (pos - start) / room)) : 0
            return toStart + ((toSpan - newSize) * t).rounded(.down)
        }
        return CuRect(
            x: place(window.x, from.x, from.w, window.w, to.x, to.w, w),
            y: place(window.y, from.y, from.h, window.h, to.y, to.h, h), w: w, h: h)
    }
}
