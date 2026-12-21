import AppKit
import HCAppCore

/// F120 (contract § 0.3; guardrail G-L5): the Live switch and the first-time "Turn on Live" button. A plain view
/// that takes only real pointer clicks: it reads each mouse-down and mouse-up's source facts off the event
/// (fields 41, 45, 42 and 7; CGEventTypes.h, macOS SDK 27.3) and hands both presses to the model, which decides
/// (`HCAppCore.LiveClick`). It never becomes first responder, has no key equivalent and refuses the
/// accessibility press, so no keyboard, VoiceOver, AppleScript or AX client can press it. It accepts the first
/// mouse, so one click works while handcuffs isn't the active app.
@MainActor
public final class LiveSwitchView: NSView {
    public let control: LiveClick.Control
    /// (the same control's mouse-down, if any; this mouse-up)
    public var onPress: (LiveClick.Press?, LiveClick.Press) -> Void = { _, _ in }
    public var title: String {
        didSet { needsDisplay = true }
    }
    public var isOn = false {
        didSet { needsDisplay = true }
    }
    public var isEnabled = true {
        didSet { needsDisplay = true }
    }
    private var down: LiveClick.Press?

    public init(control: LiveClick.Control, title: String) {
        self.control = control
        self.title = title
        super.init(frame: NSRect(x: 0, y: 0, width: 160, height: 32))
        setAccessibilityElement(true)
        setAccessibilityRole(.staticText)
        setAccessibilityLabel(title)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not used") }

    override public var acceptsFirstResponder: Bool { false }
    override public func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override public func accessibilityPerformPress() -> Bool { false }

    override public func mouseDown(with event: NSEvent) {
        down = press(event)
    }

    override public func mouseUp(with event: NSEvent) {
        let first = down
        down = nil
        onPress(first, press(event))
    }

    /// A drag away and back is still one press: the up's `inside` is what counts.
    override public func mouseDragged(with event: NSEvent) {}

    private func press(_ event: NSEvent) -> LiveClick.Press {
        let inside = bounds.contains(convert(event.locationInWindow, from: nil))
        return LiveClick.Press(
            control: control, inside: inside, facts: Self.facts(event), clickCount: event.clickCount)
    }

    static func facts(_ event: NSEvent) -> LiveClick.Facts? {
        guard let cg = event.cgEvent else { return nil }
        return LiveClick.Facts(
            sourcePid: cg.getIntegerValueField(.eventSourceUnixProcessID),
            stateID: cg.getIntegerValueField(.eventSourceStateID),
            userData: cg.getIntegerValueField(.eventSourceUserData),
            subtype: cg.getIntegerValueField(.mouseEventSubtype))
    }

    override public func draw(_ dirtyRect: NSRect) {
        let shape = NSBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), xRadius: 8, yRadius: 8)
        let fill: NSColor =
            isOn ? .systemOrange : (isEnabled ? .controlAccentColor : .disabledControlTextColor)
        fill.withAlphaComponent(isEnabled ? 0.9 : 0.35).setFill()
        shape.fill()
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 13, weight: .semibold), .foregroundColor: NSColor.white,
        ]
        let size = (title as NSString).size(withAttributes: attributes)
        let origin = NSPoint(x: (bounds.width - size.width) / 2, y: (bounds.height - size.height) / 2)
        (title as NSString).draw(at: origin, withAttributes: attributes)
    }
}
