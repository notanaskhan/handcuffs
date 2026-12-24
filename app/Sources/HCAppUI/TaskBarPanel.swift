import AppKit

/// F180 (contract § 0.2, Rev 2 R8; ADR 0036): the task bar's window. A non-activating panel that can become key,
/// so the user types into it while their own app stays the active, frontmost app (the target). The
/// non-activating mask is passed in the designated initialiser (`styleMask`), never set afterwards. It floats on
/// every Space, never hides on deactivation and is never the main window. It is shown with
/// `orderFrontRegardless()` + `makeKey()`; nothing in the app activates handcuffs (guardrail G-T5).
@MainActor
public final class TaskBarPanel: NSPanel {
    public static let styleMask: NSWindow.StyleMask = [.nonactivatingPanel, .titled, .fullSizeContentView]
    public static let size = NSSize(width: 560, height: 360)

    /// Esc (when the field editor doesn't take it) closes the bar; nothing is sent.
    public var onEscape: () -> Void = {}
    /// F120: whether the bar may hold the keyboard now (false while Live is acting).
    public var keyAllowed: () -> Bool = { true }

    public init() {
        super.init(
            contentRect: NSRect(origin: .zero, size: Self.size), styleMask: Self.styleMask,
            backing: .buffered,
            defer: true)
        isFloatingPanel = true
        level = .floating
        hidesOnDeactivate = false
        becomesKeyOnlyIfNeeded = false
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .transient]
        isReleasedWhenClosed = false
        titleVisibility = .hidden
        titlebarAppearsTransparent = true
    }

    /// Security pass HIGH 2: the agent's posted mouse events never reach our buttons (AgentClickFilter).
    override public func sendEvent(_ event: NSEvent) {
        if AgentClickFilter.drops(event) { return }
        super.sendEvent(event)
    }

    override public var canBecomeKey: Bool { keyAllowed() }
    override public var canBecomeMain: Bool { false }

    override public func cancelOperation(_ sender: Any?) { onEscape() }

    /// Shows the bar and gives it the keyboard without activating the app.
    public func present() {
        if !isVisible { center() }
        orderFrontRegardless()
        makeKey()
    }

    /// F120: shown without taking the keyboard (Live is acting in the target app).
    public func presentPassive() {
        if !isVisible { center() }
        orderFrontRegardless()
    }

    public func dismiss() { orderOut(nil) }
}
