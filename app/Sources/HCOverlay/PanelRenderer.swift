import AppKit

/// Draws overlay commands. Called by `OverlayHost` on the main thread only.
public protocol OverlayRenderer: AnyObject, Sendable {
    func apply(_ commands: [OverlayCommand])
}

/// F069: the real renderer, one `OverlayPanel` per agent. The only file that orders a window front, and only
/// with `orderFrontRegardless()`, which changes neither the key nor the main window (guardrail G-O1).
public final class PanelRenderer: OverlayRenderer, @unchecked Sendable {
    /// Touched on the main thread only.
    private var panels: [String: OverlayPanel] = [:]

    public init() {}

    public func apply(_ commands: [OverlayCommand]) {
        MainActor.assumeIsolated {
            let screens = NSScreen.screens.map(\.frame)
            for command in commands { run(command, screens: screens) }
        }
    }

    @MainActor private func run(_ command: OverlayCommand, screens: [CGRect]) {
        switch command {
        case .create(let agent):
            if panels[agent] == nil { panels[agent] = OverlayPanel() }
        case .place(let agent, let x, let y, let colour):
            guard let panel = panels[agent] else { return }
            guard let frame = OverlayGeometry.frame(x: x, y: y, size: AgentCursorView.size, screens: screens)
            else {
                panel.orderOut(nil)
                return
            }
            panel.cursorView.colour = colour
            panel.setFrameOrigin(frame.origin)
            panel.orderFrontRegardless()
        case .hide(let agent):
            panels[agent]?.orderOut(nil)
        case .hideAll:
            for panel in panels.values { panel.orderOut(nil) }
        }
    }
}
