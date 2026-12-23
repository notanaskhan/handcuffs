import Foundation

/// vision-core (docs/design/vision-first.md § 7): one screenshot's mapping between shot pixels and global screen
/// points (top-left origin, the space CGEvent and AX share). Pure; every function refuses, never clamps.
///
/// The shot is the display's frame in points fitted to a long edge (`fit`), so Retina is handled by mapping from
/// points, never device pixels. Shot → screen is the pixel's centre:
/// `X = frame.x + (x + 0.5) · frame.w / W`, `Y = frame.y + (y + 0.5) · frame.h / H`. Screen → shot is the inverse,
/// floored. A point outside `[0, W) × [0, H)` (or outside the display) is nil.
public struct ShotFrame: Sendable, Equatable {
    public var displayID: UInt32
    /// The display's frame in global points.
    public var frame: CaptureRect
    public var width: Int
    public var height: Int

    public init(displayID: UInt32, frame: CaptureRect, width: Int, height: Int) {
        self.displayID = displayID
        self.frame = frame
        self.width = width
        self.height = height
    }
}

public enum ScreenMap {
    public static let defaultLongEdge = 1024
    public static let maxLongEdge = 2576  // the API's high-resolution tier bound (design note § 0)

    /// The fixed shot size for a display of `w` × `h` points (aspect kept, never upscaled past the points).
    public static func fit(pointWidth w: Double, pointHeight h: Double, longEdge: Int = defaultLongEdge)
        -> PixelSize?
    {
        guard (1...maxLongEdge).contains(longEdge) else { return nil }
        return CaptureSizing.fit(pointWidth: w, pointHeight: h, scale: 1, maxLongEdge: longEdge)
    }

    /// The shot for a display frame, or nil (an empty or non-finite frame).
    public static func shot(displayID: UInt32, frame: CaptureRect, longEdge: Int = defaultLongEdge)
        -> ShotFrame?
    {
        guard frame.x.isFinite, frame.y.isFinite,
            let size = fit(pointWidth: frame.w, pointHeight: frame.h, longEdge: longEdge)
        else { return nil }
        return ShotFrame(displayID: displayID, frame: frame, width: size.width, height: size.height)
    }

    /// The global screen point of shot pixel (x, y), or nil when it is outside the shot.
    public static func toScreen(x: Int, y: Int, in shot: ShotFrame) -> (x: Double, y: Double)? {
        guard shot.width > 0, shot.height > 0, (0..<shot.width).contains(x), (0..<shot.height).contains(y)
        else { return nil }
        let f = shot.frame
        return (
            f.x + (Double(x) + 0.5) * f.w / Double(shot.width),
            f.y + (Double(y) + 0.5) * f.h / Double(shot.height)
        )
    }

    /// The shot pixel under a global screen point, or nil when the point is off this display.
    public static func toShot(x: Double, y: Double, in shot: ShotFrame) -> (x: Int, y: Int)? {
        let f = shot.frame
        guard x.isFinite, y.isFinite, f.w > 0, f.h > 0, x >= f.x, y >= f.y, x < f.x + f.w, y < f.y + f.h
        else { return nil }
        let px = Int(((x - f.x) * Double(shot.width) / f.w).rounded(.down))
        let py = Int(((y - f.y) * Double(shot.height) / f.h).rounded(.down))
        guard (0..<shot.width).contains(px), (0..<shot.height).contains(py) else { return nil }
        return (px, py)
    }

    /// A zoom region `[x0, x1) × [y0, y1)` of the shot as a rectangle in the display's own points (origin at
    /// the display's top-left, what a display capture's source rect takes), or nil when it is empty or outside.
    public static func sourceRect(x0: Int, y0: Int, x1: Int, y1: Int, in shot: ShotFrame) -> CaptureRect? {
        guard 0 <= x0, x0 < x1, x1 <= shot.width, 0 <= y0, y0 < y1, y1 <= shot.height else { return nil }
        let sx = shot.frame.w / Double(shot.width)
        let sy = shot.frame.h / Double(shot.height)
        return CaptureRect(
            x: Double(x0) * sx, y: Double(y0) * sy, w: Double(x1 - x0) * sx, h: Double(y1 - y0) * sy)
    }
}
