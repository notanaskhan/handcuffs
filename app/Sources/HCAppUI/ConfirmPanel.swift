import AppKit

/// F153 (contract § 1.4, R5; ADR 0053): the confirmation pop-up's window. A borderless, non-activating panel that
/// never becomes key or main, so the user's app stays active and keeps the keyboard; it takes mouse clicks only
/// (`ConfirmButton`). Everything is set in the designated initialiser and never changed afterwards:
/// - style mask exactly `[.nonactivatingPanel, .borderless]`;
/// - `isFloatingPanel` first, then the level one above `.statusBar` (the F069 cursor) and so above the F180 bar
///   (`.floating`) and below `.popUpMenu`, so our own Stop menu still covers it;
/// - on every Space and over full-screen apps, out of the window cycle, never hidden on deactivation.
/// It is shown only with `orderFrontRegardless()` (ConfirmRenderer.present); nothing activates the app (G-T5).
@MainActor
public final class ConfirmPanel: NSPanel {
    public static let styleMask: NSWindow.StyleMask = [.nonactivatingPanel, .borderless]
    public static let cardLevel = NSWindow.Level(rawValue: NSWindow.Level.statusBar.rawValue + 1)
    public static let size = NSSize(width: 440, height: 420)

    public init() {
        super.init(
            contentRect: NSRect(origin: .zero, size: Self.size), styleMask: Self.styleMask,
            backing: .buffered,
            defer: true)
        isFloatingPanel = true
        level = Self.cardLevel
        hidesOnDeactivate = false
        becomesKeyOnlyIfNeeded = true
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .transient, .ignoresCycle]
        isReleasedWhenClosed = false
        isMovableByWindowBackground = false
        backgroundColor = .windowBackgroundColor
        hasShadow = true
        animationBehavior = .none
        isExcludedFromWindowsMenu = true
    }

    /// Security pass HIGH 2: the agent's posted mouse events never reach our buttons (AgentClickFilter).
    override public func sendEvent(_ event: NSEvent) {
        if AgentClickFilter.drops(event) { return }
        super.sendEvent(event)
    }

    override public var canBecomeKey: Bool { false }
    override public var canBecomeMain: Bool { false }
}
