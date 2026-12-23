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
    public var openOnboarding: () -> Void = {}  // "Set up handcuffs…"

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
    @objc public func openOnboardingItem(_ sender: Any?) { openOnboarding() }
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
        case .openOnboarding: menuItem.action = #selector(MenuActions.openOnboardingItem(_:))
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

/// F101 (§ 0.5, G-A3): the status button from enums only (no strings in: an app's or agent's name can never
/// reach it). Graphite (human 2026-12-22): the glyph is the Tile in one of its seven states, an 18 pt template
/// image in system ink; the needs-you badge is the only colour. Live and Rehearsal still differ by fixed text,
/// not colour: every launch is Live now (ADR 0063), so the exception, Rehearsal, carries the word.
public enum StatusButtonRenderer {
    public struct Look: Equatable, Sendable {
        public let title: String
        public let tile: TileState
        public let accessibilityLabel: String
    }

    public static let rehearsalTitle = "Rehearsal"

    public static func look(mode: Mode, phase: SessionHost.Phase, mic: MicIndicator.State = .off) -> Look {
        look(mode: mode, phase: phase, mic: mic, tile: .idle)
    }

    /// Graphite: the same, with the Tile's state (an enum).
    public static func look(
        mode: Mode, phase: SessionHost.Phase, mic: MicIndicator.State, tile: TileState
    ) -> Look {
        let shown = mic == .off ? tile : .listening
        let base = mode == .live ? AppText.liveLabel : AppText.rehearsalLabel
        let label = shown == .listening ? AppText.listeningLabel : "\(base), \(shown.spoken)"
        return Look(title: mode == .live ? "" : rehearsalTitle, tile: shown, accessibilityLabel: label)
    }

    @MainActor
    public static func apply(_ look: Look, to button: NSStatusBarButton) {
        button.title = look.title
        button.image = TileImage.status(look.tile, darkBar: button.effectiveAppearance.isDark)
        button.image?.accessibilityDescription = look.accessibilityLabel
        button.imagePosition = look.title.isEmpty ? .imageOnly : .imageLeading
        button.setAccessibilityLabel(look.accessibilityLabel)
    }
}
