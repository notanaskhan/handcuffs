/// F101 (§ 3.3): the menu, as plain data. `HCAppUI.MenuRenderer` turns it into an `NSMenu`; every decision is
/// here. Order is fixed: header, mode line, (F188) the labels line once known, activity line(s), Stop, (F180) "Type a task…" and the shortcut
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
        case openSetup  // F154: "Model setup…"
        case openLive  // F120: "Live switch…" opens the switch's panel; it never sets Live itself
        case tryKeychain  // F154 (R-B): reset the denial memo and reload
        case downloadSpeech  // ADR 0065: the click is the consent to download Apple's speech model
        case openOnboarding  // "Set up handcuffs…": the first-run window, again
    }

    /// ADR 0065: speech download rows from `SpeechSetupModel.menuRows`, shown after the setup lines.
    public enum SpeechRow: Sendable, Equatable {
        case download(String)
        case line(String)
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
        pushToTalk: [ShortcutRow] = [], speech: [SpeechRow] = []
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
        if let labels = snapshot.labels {
            line(AppText.labelsLine(sends: labels.sends, spends: labels.spends))
        }
        switch snapshot.phase {
        case .starting: line(snapshot.keysPending ? AppText.waitingForKeychain : AppText.starting)  // F154 D1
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
        // ADR 0063 amendment: a paused Live session says why, and that it resumes.
        switch snapshot.livePause {
        case .secureTyping?: line(AppText.livePausedSecureMenu)
        case .resumable?: line(AppText.livePausedResumableMenu)
        case nil:
            if snapshot.mode == .rehearsal, let refused = snapshot.liveRefused {
                line(AppText.liveRefusedMenu(refused))  // ADR 0063: the launch's Live was refused
            }
        }
        Self.setupLines(snapshot).forEach(line)
        for row in speech {
            switch row {
            case .line(let title): line(title)
            case .download(let title):
                items.append(
                    Item(title: title, action: .downloadSpeech, enabled: true, separatorBefore: false))
            }
        }
        items.append(Item(title: AppText.stop, action: .stop, enabled: true, separatorBefore: true))
        items.append(
            Item(title: AppText.typeATask, action: .openTaskBar, enabled: true, separatorBefore: false))
        if let key = pushToTalk.first(where: \.checked)?.title, key != AppText.shortcutNone {
            // hands-free: press to start listening, talk, press again to stop listening
            let agent = AgentName.shown(id: nil, name: snapshot.agentName).map(AppText.sanitise)
            line(AppText.voiceHelp(key: key, agent: agent ?? AppText.defaultAgent))
        }
        items.append(
            Item(
                title: snapshot.mode == .live ? AppText.liveMenuToRehearsal : AppText.liveMenuToLive,
                action: .openLive, enabled: true, separatorBefore: false))
        items.append(
            Item(
                title: AppText.setUpHandcuffs, action: .openOnboarding, enabled: true, separatorBefore: false)
        )
        items.append(
            Item(title: AppText.modelSetup, action: .openSetup, enabled: true, separatorBefore: false))
        if snapshot.keyIssue == .denied {
            items.append(
                Item(
                    title: AppText.tryKeychainAgain, action: .tryKeychain, enabled: true,
                    separatorBefore: false))
        }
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

    /// F154: the model line and the routed key's problem, as status lines (never a value).
    static func setupLines(_ snapshot: SessionHost.Snapshot) -> [String] {
        var out: [String] = []
        switch snapshot.routing {
        case .unknown: break
        case .notSetUp: out.append(AppText.modelNotSetUp)
        case .saved(let provider, let model, let custom):
            out.append(AppText.modelSaved(provider, model, customHost: custom))
        case .fromFile(let provider, let custom):
            out.append(AppText.modelFromFile(provider, customHost: custom))
        }
        if snapshot.cloudSpeech { out.append(AppText.speechCloudMenu) }  // ADR 0088: say where the voice goes
        switch snapshot.keyIssue {
        case .denied: out.append(AppText.keychainDenied)
        case .locked: out.append(AppText.keychainLocked)
        case .ambiguous: out.append(AppText.keyAmbiguousMenu)
        case .invalid: out.append(AppText.keyInvalidMenu)
        case nil: break
        }
        return out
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
