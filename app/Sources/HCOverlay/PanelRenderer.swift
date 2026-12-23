import AppKit

/// Draws overlay commands. Called by `OverlayHost` on the main thread only.
public protocol OverlayRenderer: AnyObject, Sendable {
    func apply(_ commands: [OverlayCommand])
}

/// F069: the real renderer, one `OverlayPanel` per agent. The only file that orders a window front, and only
/// with `orderFrontRegardless()`, which changes neither the key nor the main window (guardrail G-O1).
/// Graphite: a visible cursor glides to its next point (`OverlayGeometry.glideSeconds`) while the brain's act
/// is already on its way: the move is sent right before the act's write, so the glide never delays acting. On
/// arrival it marks the target. Reduce Motion jumps instead. A hide (every stop path) orders out at once.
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
        case .place(let agent, let x, let y, let colour, let label):
            guard let panel = panels[agent] else { return }
            guard let frame = OverlayGeometry.frame(x: x, y: y, size: AgentCursorView.size, screens: screens)
            else {
                panel.orderOut(nil)
                return
            }
            panel.cursorView.colour = colour
            panel.cursorView.label = label
            glide(panel, to: frame)
        case .hide(let agent):
            panels[agent]?.cursorView.clearMark()
            panels[agent]?.orderOut(nil)
        case .hideAll:
            for panel in panels.values {
                panel.orderOut(nil)  // first: nothing waits for an animation on the stop path
                panel.cursorView.clearMark()
            }
        }
    }

    @MainActor private func glide(_ panel: OverlayPanel, to frame: CGRect) {
        let reduce = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        let from = panel.frame.origin
        let view = panel.cursorView
        guard panel.isVisible, !reduce, from != frame.origin else {
            panel.setFrameOrigin(frame.origin)
            panel.orderFrontRegardless()
            view.markTarget(reduceMotion: reduce)
            return
        }
        view.clearMark()
        view.flying = true
        NSAnimationContext.runAnimationGroup { context in
            context.duration = OverlayGeometry.glideSeconds(from: from, to: frame.origin)
            context.timingFunction = CAMediaTimingFunction(controlPoints: 0.3, 0, 0.2, 1)
            panel.animator().setFrame(CGRect(origin: frame.origin, size: panel.frame.size), display: false)
        } completionHandler: {
            MainActor.assumeIsolated {
                view.flying = false
                if panel.isVisible { view.markTarget(reduceMotion: false) }
            }
        }
    }
}
