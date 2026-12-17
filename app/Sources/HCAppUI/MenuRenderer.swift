import AppKit
import HCAppCore

/// F101 (§ 3.1): `MenuModel` → `NSMenu`. No logic: titles, enabled flags and order come from the model. Every
/// actionable item targets `MenuActions`, which forwards to the closures the app gives it (Stop's closure
/// writes the stop byte first, synchronously; HCMenuBar wires it to `SessionHost.stop`).
@MainActor
public final class MenuActions: NSObject {
    let stop: () -> Void
    let retry: () -> Void
    let quit: () -> Void

    public init(stop: @escaping () -> Void, retry: @escaping () -> Void, quit: @escaping () -> Void) {
        self.stop = stop
        self.retry = retry
        self.quit = quit
    }

    /// The app's wiring (M35b): Stop and Try again go to the session host; Quit to the app.
    public convenience init(control: SessionControl, quit: @escaping () -> Void) {
        self.init(stop: { control.stop() }, retry: { control.retry() }, quit: quit)
    }

    @objc public func stopItem(_ sender: Any?) { stop() }
    @objc public func retryItem(_ sender: Any?) { retry() }
    @objc public func quitItem(_ sender: Any?) { quit() }
}

@MainActor
public enum MenuRenderer {
    /// Replaces `menu`'s items with the model's. Menus have `autoenablesItems` off, so `enabled` is exact.
    public static func render(_ model: MenuModel, into menu: NSMenu, actions: MenuActions) {
        menu.autoenablesItems = false
        menu.removeAllItems()
        for item in model.items {
            if item.separatorBefore { menu.addItem(.separator()) }
            let menuItem = NSMenuItem(title: item.title, action: nil, keyEquivalent: "")
            switch item.action {
            case .none: break
            case .stop:
                menuItem.action = #selector(MenuActions.stopItem(_:))
                menuItem.keyEquivalent = "."
                menuItem.keyEquivalentModifierMask = [.command]
            case .retry: menuItem.action = #selector(MenuActions.retryItem(_:))
            case .quit:
                menuItem.action = #selector(MenuActions.quitItem(_:))
                menuItem.keyEquivalent = "q"
            }
            if item.action != .none { menuItem.target = actions }
            menuItem.isEnabled = item.enabled
            menu.addItem(menuItem)
        }
    }
}

/// F101 (§ 0.5, G-A3): the status button from the mode and phase only (no strings in: an app's or agent's
/// name can never reach it). Live differs by shape and fixed text, not colour alone: the plain glyph in
/// Rehearsal; a filled badge glyph plus "LIVE" in Live. F152 replaces the glyphs with the agent's art.
public enum StatusButtonRenderer {
    public struct Look: Equatable, Sendable {
        public let title: String
        public let symbol: String
        public let accessibilityLabel: String
    }

    public static let rehearsalSymbol = "hand.raised"
    public static let liveSymbol = "record.circle.fill"

    public static func look(mode: Mode, phase: SessionHost.Phase) -> Look {
        switch mode {
        case .rehearsal:
            Look(title: "", symbol: rehearsalSymbol, accessibilityLabel: AppText.rehearsalLabel)
        case .live:
            Look(title: AppText.liveBadge, symbol: liveSymbol, accessibilityLabel: AppText.liveLabel)
        }
    }

    @MainActor
    public static func apply(_ look: Look, to button: NSStatusBarButton) {
        button.title = look.title
        button.image = NSImage(
            systemSymbolName: look.symbol, accessibilityDescription: look.accessibilityLabel)
        button.imagePosition = look.title.isEmpty ? .imageOnly : .imageLeading
        button.setAccessibilityLabel(look.accessibilityLabel)
    }
}
