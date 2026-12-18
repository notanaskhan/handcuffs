import AppKit

/// F069 (docs/sprints/F069.md § 2.1, Rev 2 R2.6/R2.15; ADR 0049): one agent's character cursor window.
/// Borderless and non-activating, it never becomes key or main, takes no mouse events, stays up while our app
/// is inactive (the NSPanel default would hide it), floats on every Space and over full screen, hides in
/// Mission Control and sits at the status-bar level: never layer 0, so no layer-0 reader ever picks it.
/// Everything is set here, once; nothing changes these properties later (guardrails G-O1, G-O2).
@MainActor
public final class OverlayPanel: NSPanel {
    public static let styleMask: NSWindow.StyleMask = [.nonactivatingPanel]
    public static let behaviour: NSWindow.CollectionBehavior = [
        .canJoinAllSpaces, .transient, .ignoresCycle, .fullScreenAuxiliary,
    ]
    public static let windowLevel: NSWindow.Level = .statusBar

    public let cursorView: AgentCursorView

    public init() {
        let frame = NSRect(origin: .zero, size: AgentCursorView.size)
        cursorView = AgentCursorView(frame: frame)
        super.init(contentRect: frame, styleMask: Self.styleMask, backing: .buffered, defer: true)
        isFloatingPanel = true  // sets the level to .floating, so the level comes after it (R2.6)
        level = Self.windowLevel
        becomesKeyOnlyIfNeeded = true
        hidesOnDeactivate = false
        ignoresMouseEvents = true
        collectionBehavior = Self.behaviour
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        isExcludedFromWindowsMenu = true
        isReleasedWhenClosed = false
        animationBehavior = .none
        setAccessibilityElement(false)
        contentView = cursorView
    }

    override public var canBecomeKey: Bool { false }
    override public var canBecomeMain: Bool { false }
}
