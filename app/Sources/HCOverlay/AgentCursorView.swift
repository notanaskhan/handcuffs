import AppKit

/// F069 § 2.2: our default character cursor, until F111 draws the agent's avatar: a disc in the agent colour
/// inside a light ring, with a short pointer notch toward the top-left. The hot spot is the centre. It never
/// draws text (no avatar name, no notice) and is never an accessibility element.
@MainActor
public final class AgentCursorView: NSView {
    public static let size = NSSize(width: 28, height: 28)

    public var colour: OverlayColour = .fallback {
        didSet { needsDisplay = true }
    }

    override public init(frame: NSRect) {
        super.init(frame: frame)
        setAccessibilityElement(false)
    }

    required init?(coder: NSCoder) { nil }

    override public var isOpaque: Bool { false }

    override public func draw(_ dirtyRect: NSRect) {
        let fill = NSColor(srgbRed: colour.red, green: colour.green, blue: colour.blue, alpha: 1)
        let ring = bounds.insetBy(dx: 3, dy: 3)
        let notch = NSBezierPath()
        notch.move(to: NSPoint(x: bounds.minX + 1, y: bounds.maxY - 1))
        notch.line(to: NSPoint(x: ring.minX + 3, y: ring.midY + 3))
        notch.line(to: NSPoint(x: ring.midX - 3, y: ring.maxY - 3))
        notch.close()
        fill.setFill()
        notch.fill()
        NSColor(srgbRed: 1, green: 1, blue: 1, alpha: 0.95).setFill()
        NSBezierPath(ovalIn: ring).fill()
        fill.setFill()
        NSBezierPath(ovalIn: ring.insetBy(dx: 2, dy: 2)).fill()
    }
}
