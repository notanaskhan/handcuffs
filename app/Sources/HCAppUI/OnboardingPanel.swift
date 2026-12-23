import AppKit
import HCAppCore
import SwiftUI

/// The onboarding window: a titled, closable, non-activating panel (the user's app stays frontmost, like model
/// setup). It holds buttons only, so it never needs the keyboard. Shown with `orderFrontRegardless()`.
@MainActor
public final class OnboardingPanel {
    public let window: NSPanel
    let host: FirstClickHostingView<OnboardingView>
    public var actions: OnboardingActions
    public var onClose: () -> Void = {}
    private var delegate: CloseDelegate?

    public init(actions: OnboardingActions = .init()) {
        self.actions = actions
        window = NSPanel(
            contentRect: NSRect(origin: .zero, size: OnboardingView.size),
            styleMask: [.titled, .closable, .nonactivatingPanel, .fullSizeContentView],
            backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        window.isFloatingPanel = true
        window.hidesOnDeactivate = false
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.title = AppText.onboardingWindowTitle
        window.isMovableByWindowBackground = true
        window.backgroundColor = Graphite.surface
        let empty = OnboardingBoard.placeholder
        host = FirstClickHostingView(rootView: OnboardingView(board: empty, actions: actions))
        window.contentView = host
        let delegate = CloseDelegate { [weak self] in self?.onClose() }
        self.delegate = delegate
        window.delegate = delegate
    }

    public func render(_ board: OnboardingBoard) {
        host.rootView = OnboardingView(board: board, actions: actions)
        let size = host.fittingSize
        if window.frame.size != size { window.setContentSize(size) }
    }

    public func present() {
        if !window.isVisible { window.center() }
        window.orderFrontRegardless()
    }

    public func hide() { window.orderOut(nil) }

    private final class CloseDelegate: NSObject, NSWindowDelegate {
        let closed: () -> Void
        init(_ closed: @escaping () -> Void) { self.closed = closed }
        func windowWillClose(_ notification: Notification) { closed() }
    }
}

extension OnboardingBoard {
    /// Before the model's first render.
    @MainActor static var placeholder: OnboardingBoard {
        OnboardingBoard(OnboardingModel(probe: NoPermissions(), store: NoSettings(), launch: .app))
    }
}

private final class NoPermissions: PermissionProbe {
    func state(_ permission: Permission) -> PermissionState { .missing }
}

private final class NoSettings: SettingsStore {
    func string(forKey key: String) -> String? { nil }
    func set(_ value: String, forKey key: String) {}
}
