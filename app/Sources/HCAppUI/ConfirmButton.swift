import AppKit
import HCAppCore

/// F153 (contract Rev 2 R4/R6/R7; ADR 0053): a pop-up button that answers only for a real pointer click. It is a
/// plain view, not a control: no target-action, no key equivalent, no `performClick`, and an accessibility
/// press does nothing (it is readable, not pressable). It records the mouse-down (where, the arm epoch, the
/// event's origin facts) and, on the mouse-up, asks `ClickGate`; only an accepted click reaches `onClick`.
@MainActor
public final class ConfirmButton: NSView {
    public let kind: ConfirmCardModel.Button
    public let titleLabel: NSTextField
    /// The card's arm epoch now (nil: not armed); set by the renderer.
    public var armedEpoch: () -> Int? = { nil }
    /// An accepted click: the button and the epoch it was armed in.
    public var onClick: (ConfirmCardModel.Button, Int) -> Void = { _, _ in }
    /// Every mouse-up with its presses and whether `ClickGate` accepted it (hc-card-check prints the facts).
    public var observed: (ClickGate.Press?, ClickGate.Press, Bool) -> Void = { _, _, _ in }
    private var down: ClickGate.Press?
    /// The recorded mouse-down, if any (tests read it).
    public var pendingPress: ClickGate.Press? { down }

    public init(kind: ConfirmCardModel.Button, title: String) {
        self.kind = kind
        titleLabel = NSTextField(labelWithString: title)
        super.init(frame: NSRect(x: 0, y: 0, width: 120, height: 32))
        wantsLayer = true
        layer?.cornerRadius = 6
        layer?.borderWidth = 1
        titleLabel.alignment = .center
        titleLabel.isSelectable = false
        titleLabel.frame = bounds.insetBy(dx: 4, dy: 7)
        titleLabel.autoresizingMask = [.width, .height]
        addSubview(titleLabel)
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel(title)
        render(armed: false)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not used") }

    public func render(armed: Bool) {
        alphaValue = armed ? 1 : 0.45
        layer?.borderColor = NSColor.separatorColor.cgColor
        layer?.backgroundColor =
            (kind == .yes || kind == .now ? NSColor.controlAccentColor : NSColor.controlColor).cgColor
    }

    // a non-key panel; R4 guards it
    override public func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    /// music-fixes (human 2026-12-22): the title label is a subview over most of the button; without this, a
    /// click on the word went to the label and never reached mouseDown/mouseUp here. The button is one target.
    override public func hitTest(_ point: NSPoint) -> NSView? {
        frame.contains(point) && !isHidden ? self : nil
    }

    override public func accessibilityPerformPress() -> Bool { false }  // T5d: never an answer

    /// Drops a recorded mouse-down: the panel was laid out for another card, or hidden.
    public func forgetPress() { down = nil }

    override public func mouseDown(with event: NSEvent) {
        down = press(event)
    }

    override public func mouseUp(with event: NSEvent) {
        let up = press(event)
        let first = down
        down = nil
        let armed = armedEpoch()
        let button = ClickGate.decide(down: first, up: up, armed: armed)
        observed(first, up, button != nil)
        guard let armed, let button else { return }
        onClick(button, armed)
    }

    func press(_ event: NSEvent) -> ClickGate.Press {
        let point = convert(event.locationInWindow, from: nil)
        return ClickGate.Press(
            button: kind, inside: bounds.contains(point), epoch: armedEpoch(), origin: Self.origin(event),
            clickCount: event.clickCount)
    }

    /// The event's own origin fields (read only), or nil when AppKit has no underlying event.
    static func origin(_ event: NSEvent) -> EventOrigin? {
        guard let underlying = event.cgEvent else { return nil }
        return EventOrigin(
            sourcePid: underlying.getIntegerValueField(.eventSourceUnixProcessID),
            sourceStateID: underlying.getIntegerValueField(.eventSourceStateID),
            userData: underlying.getIntegerValueField(.eventSourceUserData),
            subtype: underlying.getIntegerValueField(.mouseEventSubtype))
    }
}
