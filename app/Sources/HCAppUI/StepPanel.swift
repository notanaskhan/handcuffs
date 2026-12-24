import AppKit
import HCAppCore
import SwiftUI

/// Graphite: the floating column's window. Borderless, non-activating, never key or main (it never takes the
/// keyboard: the user's app keeps it), clear background so the opaque cards draw their own corners and shadow.
/// On every Space and over full-screen apps, out of the window cycle. Shown only with `orderFrontRegardless()`.
/// Phase A: it ignores the mouse by default (an agent's click goes through to the app under it); `PanelHover`
/// (StepHover.swift) lets it take clicks only under the user's own resting pointer. Its level is
/// `PanelHover.layer`, which the client's stale-click guard reads as "ours, click-through".
@MainActor
public final class StepPanel: NSPanel {
    public static let styleMask: NSWindow.StyleMask = [.nonactivatingPanel, .borderless]

    public init() {
        super.init(
            contentRect: NSRect(x: 0, y: 0, width: Graphite.panelWidth + 24, height: 80),
            styleMask: Self.styleMask,
            backing: .buffered, defer: true)
        isFloatingPanel = true
        level = NSWindow.Level(rawValue: PanelHover.layer)
        ignoresMouseEvents = true
        hidesOnDeactivate = false
        becomesKeyOnlyIfNeeded = true
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .transient, .ignoresCycle]
        isReleasedWhenClosed = false
        isMovableByWindowBackground = false
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false  // the cards draw their one soft shadow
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

/// A hosting view that answers the first click (the panel is never key, so a click must not be eaten).
final class FirstClickHostingView<Content: View>: NSHostingView<Content> {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// `StepBoard` → the panel: sizes it to its content, places it (top-right, or top-left when the target's
/// window would be under it) and orders it out when there is nothing to show.
@MainActor
public final class StepPanelRenderer {
    public let panel: StepPanel
    let host: FirstClickHostingView<StepPanelView>
    public var actions: StepPanelActions
    /// The visible frame of the menu-bar screen and the target window to avoid (AppKit space); tests pass fakes.
    public var screen: @MainActor () -> CGRect = { NSScreen.screens.first?.visibleFrame ?? .zero }
    public var avoid: @MainActor () -> CGRect? = { nil }
    public private(set) var board: StepBoard?
    private lazy var hover = StepHover(panel: panel)

    public init(panel: StepPanel = StepPanel(), actions: StepPanelActions) {
        self.panel = panel
        self.actions = actions
        let empty = StepBoard(agent: "", tile: .idle, caption: nil, task: nil, steps: [], ending: nil)
        host = FirstClickHostingView(rootView: StepPanelView(board: empty, actions: actions))
        panel.contentView = host
    }

    public func render(_ board: StepBoard, keys: [String]) {
        self.board = board
        guard !board.isEmpty else {
            hover.stop()
            panel.orderOut(nil)
            return
        }
        host.rootView = StepPanelView(board: board, keys: keys, actions: actions)
        let size = host.fittingSize
        let visible = screen()
        let corner = PanelPlacement.corner(size: size, visible: visible, avoid: avoid())
        let frame = PanelPlacement.frame(corner, size: size, visible: visible)
        // the view's 12 pt shadow margin sits outside the 8 pt gap
        panel.setFrame(frame.offsetBy(dx: corner == .right ? 12 : -12, dy: 12), display: true)
        if !panel.isVisible { panel.orderFrontRegardless() }
        hover.start()
    }

    /// Every stop path hides nothing here (the column shows "Stopped."); quitting hides it.
    public func hide() {
        hover.stop()
        panel.orderOut(nil)
    }
}
