import AppKit
import HCAppCore

/// Phase A: the step column's click-through switch (`PanelHover`'s rule) on AppKit. While the panel is shown, a
/// `PanelHover.checkSeconds` timer reads the pointer and how long ago the HID system saw a real mouse move
/// (`PanelHover.Tracker`: a warp posts none), then sets `ignoresMouseEvents` and the alpha. No event monitor and
/// no tap (guardrail G-T4); the HID read needs no permission.
/// https://developer.apple.com/documentation/appkit/nswindow/ignoresmouseevents
/// https://developer.apple.com/documentation/coregraphics/cgeventsource/secondssincelasteventtype(_:eventtype:)
@MainActor
final class StepHover {
    private let panel: NSPanel
    private var timer: Timer?
    private var tracker = PanelHover.Tracker()

    init(panel: NSPanel) {
        self.panel = panel
    }

    func start() {
        guard timer == nil else { return }
        timer = Timer.scheduledTimer(withTimeInterval: PanelHover.checkSeconds, repeats: true) {
            [weak self] _ in
            MainActor.assumeIsolated { self?.apply() }
        }
        apply()
    }

    func stop() {
        timer?.invalidate()
        timer = nil
        panel.ignoresMouseEvents = true
        panel.alphaValue = 1
    }

    private func apply() {
        let kinds: [CGEventType] = [.mouseMoved, .leftMouseDragged, .rightMouseDragged]
        let age =
            kinds.map { CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: $0) }.min() ?? 1e9
        let pointer = NSEvent.mouseLocation
        tracker.tick(pointer: pointer, hidMoveAge: age.isFinite ? age : 1e9)
        let look = PanelHover.look(pointer: pointer, panel: panel.frame, lastUser: tracker.lastUser)
        if panel.ignoresMouseEvents == look.takesClicks { panel.ignoresMouseEvents = !look.takesClicks }
        if panel.alphaValue != CGFloat(look.alpha) { panel.alphaValue = CGFloat(look.alpha) }
    }
}
