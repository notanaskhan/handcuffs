/// F101 (§ 3.3): the menu, as plain data. `HCAppUI.MenuRenderer` turns it into an `NSMenu`; every decision is
/// here. Order is fixed: header, mode line, activity line(s), Stop, (F180) "Type a task…" and the shortcut
/// submenu, build line, Quit. Stop is present and enabled in every state (I1, M22); all strings come from
/// `AppText`. "Type a task…" is enabled in every state too (the bar itself says why it can't send).
public struct MenuModel: Sendable, Equatable {
    public enum Action: Sendable, Equatable {
        case none
        case stop
        case retry
        case quit
        case openTaskBar  // F180
        case shortcut(Int)  // F180: an index into `Hotkey.presets`
        case pushToTalkKey(Int)  // F102: an index into `PushToTalk.presets`
    }

    public struct Item: Sendable, Equatable {
        public let title: String
        public let action: Action
        public let enabled: Bool
        public let separatorBefore: Bool
        public var checked = false
        public var children: [Item] = []
    }

    /// F180: one row of the shortcut submenu (from `HotkeyController.menuRows`).
    public struct ShortcutRow: Sendable, Equatable {
        public let title: String
        public let checked: Bool
        public let enabled: Bool

        public init(title: String, checked: Bool, enabled: Bool) {
            self.title = title
            self.checked = checked
            self.enabled = enabled
        }
    }

    public let items: [Item]
    public let mode: Mode
    public let phase: SessionHost.Phase

    public init(
        _ snapshot: SessionHost.Snapshot, build: String, shortcuts: [ShortcutRow] = [],
        pushToTalk: [ShortcutRow] = []
    ) {
        mode = snapshot.mode
        phase = snapshot.phase
        var items: [Item] = [
            Item(
                title: AppText.header(agent: snapshot.agentName), action: .none, enabled: false,
                separatorBefore: false),
            Item(
                title: snapshot.mode == .live ? AppText.liveLine : AppText.rehearsalLine, action: .none,
                enabled: false, separatorBefore: false),
        ]
        func line(_ title: String) {
            items.append(Item(title: title, action: .none, enabled: false, separatorBefore: false))
        }
        switch snapshot.phase {
        case .starting: line(AppText.starting)
        case .ready: line(AppText.ready)
        case .working(let app): line(AppText.working(in: app))
        case .stopping, .quitting: line(AppText.stopping)
        case .otherSession:
            line(AppText.otherSession)
            line(AppText.otherSessionHint)
        case .failed(let failure):
            line(failure == .noBrain ? AppText.noBrain : AppText.brainDidNotStart)
            items.append(Item(title: AppText.retry, action: .retry, enabled: true, separatorBefore: false))
        }
        if snapshot.unexpectedLive { line(AppText.unexpectedLive) }
        items.append(Item(title: AppText.stop, action: .stop, enabled: true, separatorBefore: true))
        items.append(
            Item(title: AppText.typeATask, action: .openTaskBar, enabled: true, separatorBefore: false))
        if !shortcuts.isEmpty {
            items.append(Self.submenu(AppText.shortcutMenu, shortcuts, MenuModel.Action.shortcut))
        }
        if !pushToTalk.isEmpty {
            items.append(Self.submenu(AppText.pushToTalkMenu, pushToTalk, MenuModel.Action.pushToTalkKey))
        }
        items.append(
            Item(title: AppText.build(signing: build), action: .none, enabled: false, separatorBefore: true))
        items.append(Item(title: AppText.quit, action: .quit, enabled: true, separatorBefore: false))
        self.items = items
    }

    static func submenu(_ title: String, _ rows: [ShortcutRow], _ action: (Int) -> Action) -> Item {
        var submenu = Item(title: title, action: .none, enabled: true, separatorBefore: false)
        submenu.children = rows.enumerated().map { index, row in
            var item = Item(
                title: row.title, action: action(index), enabled: row.enabled, separatorBefore: false)
            item.checked = row.checked
            return item
        }
        return submenu
    }
}

/// F101 (§ 3.5): how this build was signed, read from the bundle's Info.plist key `HCSigningMode` (written by
/// app/Support/sign.sh before signing). Only known modes are shown; anything else reads "unknown signing".
public enum SigningInfo {
    public static let infoKey = "HCSigningMode"

    public static func line(info: [String: Any]) -> String {
        switch info[infoKey] as? String {
        case "adhoc": "ad-hoc signed"
        case let mode? where mode.hasPrefix("self-signed"): "self-signed"
        default: "unknown signing"
        }
    }
}
