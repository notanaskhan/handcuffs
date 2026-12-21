import AppKit
import HCAppCore
import HCAppUI

/// F101: the AppKit glue. An accessory (menu-bar only) app: one status item whose menu is rebuilt from
/// `MenuModel` every time it opens and whenever the host's snapshot changes. All decisions are in HCAppCore.
/// The host runs on the main queue; nothing here waits on the brain (I3).
/// F180: the task bar (TaskBarWiring). The menu's Stop and the bar's Stop are the same closure; the frontmost
/// app is captured when the menu opens, before "Type a task…" can show anything.
/// F102: push-to-talk (PTTWiring) on the same registrar as the task bar's shortcut (started second); the host's
/// `mic` / `heard` go to it, and so does every tree end; the status item shows the mic while it may be open.
/// F153: the confirmation pop-up (ConfirmWiring): the host's confirm events go to it, and every stop hides it.
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private var statusItem: NSStatusItem?
    private let menu = NSMenu()
    private var host: SessionHost?
    private var snapshot = SessionHost.Snapshot.initial
    private var actions: MenuActions?
    private var quitting = false
    private let info = Bundle.main.infoDictionary ?? [:]
    private let workspace = NSTaskWorkspace()
    private var taskBar: TaskBarWiring?
    private var ptt: PTTWiring?
    private var setup: ModelSetupWiring?
    private var live: LiveWiring?  // F120: the Live switch's panel
    private var confirm: ConfirmWiring?
    private var capturedAtMenuOpen: TaskApp?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApplication.shared.setActivationPolicy(.accessory)
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem = item
        menu.delegate = self
        item.menu = menu
        let info = info
        let settings = AppSettings()
        // F154: one key store, shared by the key source and model setup (its "Try again" resets this memo);
        // a spawn gets only the routed provider's key (R-A).
        let keyStore = KeyStore(backend: RealKeychain())
        let setup = ModelSetupWiring(keyStore: keyStore, settings: settings)
        self.setup = setup
        let host = SessionHost(
            queue: .main, launcher: RealSpawnLauncher(), group: RealGroupControl(),
            scheduler: DispatchScheduler(queue: .main), locate: { BrainLocator.locate(info: info) },
            environment: ProcessInfo.processInfo.environment,
            keys: KeychainKeySource(store: keyStore, routed: setup.resolver),
            onChange: { [weak self] snapshot in
                MainActor.assumeIsolated {
                    self?.snapshot = snapshot
                    self?.taskBar?.snapshot(snapshot)
                    self?.live?.snapshot(snapshot)
                    self?.setup?.refresh()
                    self?.render()
                }
            })
        self.host = host
        setup.attach(host: host)
        // The one Stop for the menu and the task bar (I2): both call SessionHost.stop().
        actions = MenuActions(
            control: host, quit: { NSApplication.shared.terminate(nil) },
            openTaskBar: { [weak self] in self?.taskBar?.openFromMenu(captured: self?.capturedAtMenuOpen) },
            shortcut: { [weak self] index in self?.chooseShortcut(index) },
            pushToTalk: { [weak self] index in self?.choosePushToTalk(index) })
        actions?.openSetup = { [weak setup] in setup?.open() }
        actions?.tryKeychain = { [weak setup] in setup?.tryKeychainAgain() }
        // F120: every launch starts in Rehearsal (nothing Live is stored, only "explanation seen")
        let live = LiveWiring(host: host, store: LiveExplanationDefaults())
        self.live = live
        actions?.openLive = { [weak live] in live?.open() }
        let selfIDs = Set([Bundle.main.bundleIdentifier, TaskTarget.placeholderID].compactMap { $0 })
        let taskBar = TaskBarWiring(
            host: host, workspace: workspace, selfIDs: selfIDs, stop: { [weak host] in host?.stop() })
        self.taskBar = taskBar
        // F153: the confirmation pop-up; submits (typed and spoken) are refused while a card is up.
        confirm = ConfirmWiring(host: host, bar: taskBar.model)
        let ptt = PTTWiring(bar: taskBar) { [weak self] in self?.render() }
        self.ptt = ptt
        host.onTask = { [weak taskBar, weak ptt] event in
            MainActor.assumeIsolated {
                taskBar?.task(event)
                if case .treeEnded = event { ptt?.treeEnded() }
            }
        }
        host.onVoice = { [weak ptt] message in MainActor.assumeIsolated { ptt?.voice(message) } }
        let registrar = CarbonHotkeyRegistrar()
        taskBar.startHotkey(
            registrar: registrar, store: settings, pushToTalk: { [weak ptt] in ptt?.hotkeys?.spec })
        ptt.startHotkey(
            registrar: registrar, store: settings, taskBar: { [weak taskBar] in taskBar?.hotkeys?.spec })
        render()  // the status item shows before any tree exists (a host spawns nothing until start())
        AppSignals.install { NSApplication.shared.terminate(nil) }
        host.start()
    }

    func menuWillOpen(_ menu: NSMenu) { capturedAtMenuOpen = workspace.frontmost() }

    func menuNeedsUpdate(_ menu: NSMenu) { render() }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let host, !quitting else { return quitting ? .terminateLater : .terminateNow }
        quitting = true
        taskBar?.quit()
        ptt?.quit()
        host.quit { _ in
            MainActor.assumeIsolated { NSApplication.shared.reply(toApplicationShouldTerminate: true) }
        }
        return .terminateLater
    }

    private func chooseShortcut(_ index: Int) {
        guard Hotkey.presets.indices.contains(index) else { return }
        taskBar?.hotkeys?.choose(Hotkey.presets[index].spec)
        render()
    }

    private func choosePushToTalk(_ index: Int) {
        guard PushToTalk.presets.indices.contains(index) else { return }
        _ = ptt?.choose(PushToTalk.presets[index].spec)
        render()
    }

    private func render() {
        guard let actions else { return }
        func rows(_ controller: HotkeyController?) -> [MenuModel.ShortcutRow] {
            (controller?.menuRows ?? []).map {
                MenuModel.ShortcutRow(title: $0.title, checked: $0.checked, enabled: $0.enabled)
            }
        }
        let model = MenuModel(
            snapshot, build: SigningInfo.line(info: info), shortcuts: rows(taskBar?.hotkeys),
            pushToTalk: rows(ptt?.hotkeys))
        MenuRenderer.render(model, into: menu, actions: actions)
        if let button = statusItem?.button {
            let mic = ptt?.model.indicator ?? .off
            StatusButtonRenderer.apply(
                StatusButtonRenderer.look(mode: model.mode, phase: model.phase, mic: mic), to: button)
        }
    }
}
