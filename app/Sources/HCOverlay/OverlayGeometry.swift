import CoreGraphics

/// F069 § 2.3: from the observation frames' space to AppKit's. AX global coordinates start at the top-left of
/// the primary display with y down; AppKit's start at its bottom-left with y up. `screens` are AppKit frames,
/// the primary (menu-bar) screen first, as `NSScreen.screens` lists them.
public enum OverlayGeometry {
    /// The panel frame centred on the point, or nil when the point is on no screen (the panel is hidden then,
    /// never parked off-screen).
    public static func frame(x: Int, y: Int, size: CGSize, screens: [CGRect]) -> CGRect? {
        guard let primary = screens.first, size.width > 0, size.height > 0 else { return nil }
        let point = CGPoint(x: CGFloat(x), y: primary.maxY - CGFloat(y))
        guard screens.contains(where: { $0.contains(point) }) else { return nil }
        return CGRect(
            x: point.x - size.width / 2, y: point.y - size.height / 2, width: size.width, height: size.height)
    }

    /// Graphite's glide budget: 120 ms + 0.25 ms per point of travel, capped at 320 ms.
    public static func glideSeconds(from a: CGPoint, to b: CGPoint) -> Double {
        let distance = Double(hypot(b.x - a.x, b.y - a.y))
        return min(0.32, 0.12 + 0.000_25 * distance)
    }
}
