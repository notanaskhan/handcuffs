import AppKit
import HCAppCore

/// F120 (contract § 0.3; ADR 0058, ADR 0063): the Live switch's own small panel. Non-activating and never key
/// (nothing in it takes the keyboard), so opening it never moves focus from the user's app. No logic: it shows
/// `LiveSwitchModel`'s lines and forwards each press of the `LiveSwitchView`.
@MainActor
public final class LivePanel: NSObject {
    public let window: NSPanel
    public let toggle = LiveSwitchView(control: .toggle, title: "Live: off")
    let status = NSTextField(wrappingLabelWithString: "")
    let note = NSTextField(wrappingLabelWithString: "")

    public override init() {
        window = NeverKeyPanel(
            contentRect: NSRect(x: 0, y: 0, width: 420, height: 180),
            styleMask: [.titled, .closable, .nonactivatingPanel], backing: .buffered, defer: true)
        super.init()
        window.isReleasedWhenClosed = false
        window.isFloatingPanel = true
        window.hidesOnDeactivate = false
        window.title = AppText.livePanelTitle
        let stack = NSStackView(views: [toggle, status, note])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 10
        stack.edgeInsets = NSEdgeInsets(top: 16, left: 16, bottom: 16, right: 16)
        toggle.translatesAutoresizingMaskIntoConstraints = false
        toggle.widthAnchor.constraint(equalToConstant: 160).isActive = true
        toggle.heightAnchor.constraint(equalToConstant: 32).isActive = true
        window.contentView = stack
    }

    public func render(_ model: LiveSwitchModel) {
        toggle.title = model.switchTitle
        toggle.isOn = model.state == .live
        toggle.isEnabled = model.enabled || model.state == .live
        status.stringValue = model.statusLine
        note.stringValue = model.noteLine ?? ""
        note.isHidden = model.noteLine == nil
    }

    /// Shows the panel over everything without activating handcuffs or taking the keyboard.
    public func present() {
        if !window.isVisible { window.center() }
        window.orderFrontRegardless()
    }
}

/// A panel that never becomes key or main: the switch takes clicks only (acceptsFirstMouse), never keys.
final class NeverKeyPanel: NSPanel {
    /// Security pass HIGH 2: the agent's posted mouse events never reach the switch (AgentClickFilter).
    override func sendEvent(_ event: NSEvent) {
        if AgentClickFilter.drops(event) { return }
        super.sendEvent(event)
    }

    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}
