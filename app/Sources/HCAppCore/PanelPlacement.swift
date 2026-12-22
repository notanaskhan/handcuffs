import CoreGraphics

/// Graphite ("Never in the way"): where the step panel goes. Its column sits 8 pt under the menu bar in the
/// top-right corner of the screen's visible frame. When the target (the app's window) would sit under it, it
/// moves to the top-left corner; when both corners overlap, the one that covers less of the target wins.
/// AppKit coordinates (y up) throughout.
public enum PanelPlacement {
    public static let gap: CGFloat = 8

    public enum Corner: Sendable, Equatable { case right, left }

    public static func corner(size: CGSize, visible: CGRect, avoid: CGRect?) -> Corner {
        guard let avoid, !avoid.isEmpty else { return .right }
        let right = frame(.right, size: size, visible: visible)
        let left = frame(.left, size: size, visible: visible)
        let onRight = area(right.intersection(avoid))
        guard onRight > 0 else { return .right }
        return area(left.intersection(avoid)) < onRight ? .left : .right
    }

    public static func frame(_ corner: Corner, size: CGSize, visible: CGRect) -> CGRect {
        let y = visible.maxY - gap - size.height
        let x =
            switch corner {
            case .right: visible.maxX - gap - size.width
            case .left: visible.minX + gap
            }
        return CGRect(x: x, y: y, width: size.width, height: size.height)
    }

    /// The panel's frame for this content size.
    public static func place(size: CGSize, visible: CGRect, avoid: CGRect?) -> CGRect {
        frame(corner(size: size, visible: visible, avoid: avoid), size: size, visible: visible)
    }

    /// A window's frame from Core Graphics' global space (top-left of the primary display, y down) to AppKit's.
    public static func appKit(_ cg: CGRect, primaryHeight: CGFloat) -> CGRect {
        CGRect(x: cg.minX, y: primaryHeight - cg.maxY, width: cg.width, height: cg.height)
    }

    static func area(_ rect: CGRect) -> CGFloat {
        rect.isNull || rect.isEmpty ? 0 : rect.width * rect.height
    }
}
