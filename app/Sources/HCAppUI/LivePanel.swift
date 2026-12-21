import AppKit
import HCAppCore

/// F120 (contract § 0.3; ADR 0058): the Live switch's own small panel. Non-activating and never key (nothing in
/// it takes the keyboard), so opening it never moves focus from the user's app. No logic: it shows
/// `LiveSwitchModel`'s lines and forwards each press of the two `LiveSwitchView`s, and the explanation's Cancel
/// (a plain button: cancelling never raises anything).
@MainActor
public final class LivePanel: NSObject {
    public let window: NSPanel
    public let toggle = LiveSwitchView(control: .toggle, title: "Live: off")
    public let turnOn = LiveSwitchView(control: .turnOn, title: AppText.liveTurnOn)
    let status = NSTextField(wrappingLabelWithString: "")
    let note = NSTextField(wrappingLabelWithString: "")
    let explanation = NSTextField(wrappingLabelWithString: AppText.liveExplanation)
    let cancelButton = NSButton(title: AppText.liveCancel, target: nil, action: nil)
    public var onCancel: () -> Void = {}

    public override init() {
        window = NeverKeyPanel(
            contentRect: NSRect(x: 0, y: 0, width: 420, height: 300),
            styleMask: [.titled, .closable, .nonactivatingPanel], backing: .buffered, defer: true)
        super.init()
        window.isReleasedWhenClosed = false
        window.isFloatingPanel = true
        window.hidesOnDeactivate = false
        window.title = AppText.livePanelTitle
        cancelButton.target = self
        cancelButton.action = #selector(cancelClicked)
        cancelButton.refusesFirstResponder = true
        let explainTitle = NSTextField(labelWithString: AppText.liveExplanationTitle)
        explainTitle.font = .boldSystemFont(ofSize: 13)
        let buttons = NSStackView(views: [cancelButton, turnOn])
        let stack = NSStackView(views: [toggle, status, note, explainTitle, explanation, buttons])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 10
        stack.edgeInsets = NSEdgeInsets(top: 16, left: 16, bottom: 16, right: 16)
        for view in [toggle, turnOn] {
            view.translatesAutoresizingMaskIntoConstraints = false
            view.widthAnchor.constraint(equalToConstant: 160).isActive = true
            view.heightAnchor.constraint(equalToConstant: 32).isActive = true
        }
        window.contentView = stack
        explanationViews = [explainTitle, explanation, buttons]
    }

    private var explanationViews: [NSView] = []

    public func render(_ model: LiveSwitchModel) {
        toggle.title = model.switchTitle
        toggle.isOn = model.state == .live
        toggle.isEnabled = model.enabled || model.state == .live
        status.stringValue = model.statusLine
        note.stringValue = model.noteLine ?? ""
        note.isHidden = model.noteLine == nil
        for view in explanationViews { view.isHidden = !model.showsExplanation }
    }

    /// Shows the panel over everything without activating handcuffs or taking the keyboard.
    public func present() {
        if !window.isVisible { window.center() }
        window.orderFrontRegardless()
    }

    @objc func cancelClicked() { onCancel() }
}

/// A panel that never becomes key or main: the switch takes clicks only (acceptsFirstMouse), never keys.
final class NeverKeyPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}
