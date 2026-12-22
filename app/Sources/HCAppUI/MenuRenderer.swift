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
    let openTaskBar: () -> Void
    let shortcut: (Int) -> Void
    let pushToTalk: (Int) -> Void
    /// F154: "Model setup…" and "Try the keychain again" (set by the app after model setup is wired).
    public var openSetup: () -> Void = {}
    public var openLive: () -> Void = {}  // F120: opens the Live panel only
    public var tryKeychain: () -> Void = {}
    public var downloadSpeech: () -> Void = {}  // ADR 0065: the user's consent click

    public init(
        stop: @escaping () -> Void, retry: @escaping () -> Void, quit: @escaping () -> Void,
        openTaskBar: @escaping () -> Void = {}, shortcut: @escaping (Int) -> Void = { _ in },
        pushToTalk: @escaping (Int) -> Void = { _ in }
    ) {
        self.stop = stop
        self.retry = retry
        self.quit = quit
        self.openTaskBar = openTaskBar
        self.shortcut = shortcut
        self.pushToTalk = pushToTalk
    }

    /// The app's wiring (M35b): Stop and Try again go to the session host; Quit to the app.
    /// F180: plus "Type a task…" and the shortcut submenu.
    public convenience init(
        control: SessionControl, quit: @escaping () -> Void, openTaskBar: @escaping () -> Void = {},
        shortcut: @escaping (Int) -> Void = { _ in }, pushToTalk: @escaping (Int) -> Void = { _ in }
    ) {
        self.init(
            stop: { control.stop() }, retry: { control.retry() }, quit: quit, openTaskBar: openTaskBar,
            shortcut: shortcut, pushToTalk: pushToTalk)
    }

    @objc public func stopItem(_ sender: Any?) { stop() }
    @objc public func retryItem(_ sender: Any?) { retry() }
    @objc public func quitItem(_ sender: Any?) { quit() }
    @objc public func openTaskBarItem(_ sender: Any?) { openTaskBar() }
    @objc public func shortcutItem(_ sender: NSMenuItem) { shortcut(sender.tag) }
    @objc public func pushToTalkItem(_ sender: NSMenuItem) { pushToTalk(sender.tag) }
    @objc public func openSetupItem(_ sender: Any?) { openSetup() }
    @objc public func openLiveItem(_ sender: Any?) { openLive() }
    @objc public func tryKeychainItem(_ sender: Any?) { tryKeychain() }
    @objc public func downloadSpeechItem(_ sender: Any?) { downloadSpeech() }
}

@MainActor
public enum MenuRenderer {
    /// Replaces `menu`'s items with the model's. Menus have `autoenablesItems` off, so `enabled` is exact.
    public static func render(_ model: MenuModel, into menu: NSMenu, actions: MenuActions) {
        menu.autoenablesItems = false
        menu.removeAllItems()
        for item in model.items {
            if item.separatorBefore { menu.addItem(.separator()) }
            menu.addItem(makeItem(item, actions: actions))
        }
    }

    static func makeItem(_ item: MenuModel.Item, actions: MenuActions) -> NSMenuItem {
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
        case .openTaskBar: menuItem.action = #selector(MenuActions.openTaskBarItem(_:))
        case .shortcut(let index):
            menuItem.action = #selector(MenuActions.shortcutItem(_:))
            menuItem.tag = index
        case .pushToTalkKey(let index):
            menuItem.action = #selector(MenuActions.pushToTalkItem(_:))
            menuItem.tag = index
        case .openSetup: menuItem.action = #selector(MenuActions.openSetupItem(_:))
        case .openLive: menuItem.action = #selector(MenuActions.openLiveItem(_:))
        case .tryKeychain: menuItem.action = #selector(MenuActions.tryKeychainItem(_:))
        case .downloadSpeech: menuItem.action = #selector(MenuActions.downloadSpeechItem(_:))
        }
        if item.action != .none { menuItem.target = actions }
        menuItem.isEnabled = item.enabled
        menuItem.state = item.checked ? .on : .off
        if !item.children.isEmpty {
            let submenu = NSMenu(title: item.title)
            submenu.autoenablesItems = false
            for child in item.children { submenu.addItem(makeItem(child, actions: actions)) }
            menuItem.submenu = submenu
        }
        return menuItem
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
    /// F102: shown while the microphone may be open (MicIndicator; an enum in, never a string).
    public static let micSymbol = "mic.fill"

    public static func look(mode: Mode, phase: SessionHost.Phase, mic: MicIndicator.State = .off) -> Look {
        let base =
            switch mode {
            case .rehearsal:
                Look(title: "", symbol: rehearsalSymbol, accessibilityLabel: AppText.rehearsalLabel)
            case .live:
                Look(title: AppText.liveBadge, symbol: liveSymbol, accessibilityLabel: AppText.liveLabel)
            }
        guard mic != .off else { return base }
        return Look(title: base.title, symbol: micSymbol, accessibilityLabel: AppText.listeningLabel)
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
