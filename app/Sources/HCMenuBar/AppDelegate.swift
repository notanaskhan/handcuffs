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
    private var suspendWatch: SuspendWatch?  // lock / sleep: listening off (ADR 0068 amendment 2026-12-24)
    private var setup: ModelSetupWiring?
    private var live: LiveWiring?  // F120: the Live switch's panel
    private var confirm: ConfirmWiring?
    private var graphite: GraphiteWiring?  // the Tile and the floating step column
    private var onboarding: OnboardingWiring?  // first run and "Set up handcuffs…"
    private var capturedAtMenuOpen: TaskApp?
    /// ADR 0065: the speech download offer (status read at launch, on a speech refusal and on menu open).
    private let speech = SpeechSetupModel(assets: SystemSpeechAssets(locale: .current))

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApplication.shared.setActivationPolicy(.accessory)
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem = item
        menu.delegate = self
        item.menu = menu
        let info = info
        let settings = AppSettings()
        AgentName.configure(settings.agentDisplayName)  // Graphite: "Housefly" unless the user named it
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
            secureTyping: { SecureTyping.isOn() },  // ADR 0063 amendment: a pause, not a missing grant
            onChange: { [weak self] snapshot in
                MainActor.assumeIsolated {
                    self?.snapshot = snapshot
                    self?.taskBar?.snapshot(snapshot)
                    self?.graphite?.snapshot(snapshot)
                    self?.live?.snapshot(snapshot)
                    self?.onboarding?.snapshot(snapshot)
                    self?.ptt?.snapshot(snapshot)  // after the bar's: a tree listening waits for is ready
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
        // ADR 0063: every launch starts Live (the wiring grants before `host.start()`; nothing Live is stored)
        let live = LiveWiring(host: host)
        self.live = live
        actions?.openLive = { [weak live] in live?.open() }
        speech.onChange = { [weak self] in
            self?.render()
            self?.onboarding?.speechChanged()
        }
        actions?.downloadSpeech = { [weak self] in
            guard let speech = self?.speech else { return }
            Task { await speech.download() }  // the click is the consent
        }
        let selfIDs = Set([Bundle.main.bundleIdentifier, TaskTarget.placeholderID].compactMap { $0 })
        let taskBar = TaskBarWiring(
            host: host, workspace: workspace, selfIDs: selfIDs, stop: { [weak host] in host?.stop() })
        self.taskBar = taskBar
        taskBar.driver.resumeLive = { [weak live] in live?.resumeForTask() }  // ADR 0063 amendment
        // F153: the confirmation pop-up; submits (typed and spoken) are refused while a card is up.
        confirm = ConfirmWiring(host: host, bar: taskBar.model)
        let ptt = PTTWiring(bar: taskBar) { [weak self] in self?.render() }
        self.ptt = ptt
        connectVoiceCards(ptt)
        suspendWatch = SuspendWatch { [weak ptt] in ptt?.systemSuspended() }
        let graphite = GraphiteWiring(bar: taskBar, host: host)
        self.graphite = graphite
        graphite.tileChanged = { [weak self] in self?.renderStatus() }
        graphite.keys = { [weak ptt] in Self.keycaps(ptt?.hotkeys?.spec) }
        ptt.model.speechHint = { [weak self] in
            guard let speech = self?.speech else { return nil }
            Task { await speech.refresh() }  // the next line and the menu catch up
            return speech.pttHint
        }
        let onboarding = OnboardingWiring(
            settings: settings, bar: taskBar, host: host, speech: speech,
            openModelSetup: { [weak setup] in setup?.open() })
        self.onboarding = onboarding
        onboarding.voiceKey = { [weak ptt] in Self.keycaps(ptt?.hotkeys?.spec).joined() }
        actions?.openOnboarding = { [weak onboarding] in onboarding?.open() }
        host.onTask = { [weak taskBar, weak ptt, weak graphite, weak onboarding] event in
            MainActor.assumeIsolated {
                graphite?.task(event)  // first: it reads the event before the bar forgets the task
                onboarding?.task(event)
                taskBar?.task(event)
                if case .treeEnded(let reason, let stopIssued) = event {
                    ptt?.treeEnded(reason, stopIssued: stopIssued)
                }
                if case .brain(.result(let r)) = event { ptt?.result(r) }  // v0.2 spoken answers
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
        Task { [speech] in await speech.refresh() }  // reads status only
        onboarding.startIfNeeded()  // first launch, or setup left part way (reads only; asks nothing)
    }

    func menuWillOpen(_ menu: NSMenu) { capturedAtMenuOpen = workspace.frontmost() }

    func menuNeedsUpdate(_ menu: NSMenu) {
        render()
        Task { [speech] in await speech.refresh() }  // e.g. installed from elsewhere; re-renders on change
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let host, !quitting else { return quitting ? .terminateLater : .terminateNow }
        quitting = true
        taskBar?.quit()
        ptt?.quit()
        suspendWatch?.stop()
        graphite?.quit()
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
            pushToTalk: rows(ptt?.hotkeys), speech: speech.menuRows)
        MenuRenderer.render(model, into: menu, actions: actions)
        renderStatus()
        graphite?.refresh()
    }

    /// The status item only (the Tile changes often; the menu is rebuilt on its own events).
    private func renderStatus() {
        guard let button = statusItem?.button else { return }
        let mic = ptt?.model.indicator ?? .off
        let look = StatusButtonRenderer.look(
            mode: snapshot.mode, phase: snapshot.phase, mic: mic, tile: graphite?.tile ?? .idle)
        StatusButtonRenderer.apply(look, to: button)
    }

    /// The push-to-talk key as keycaps, from its menu preset title ("⌃⌥V" → ⌃ ⌥ V).
    static func keycaps(_ spec: HotkeySpec?) -> [String] {
        guard let spec, let title = PushToTalk.presets.first(where: { $0.spec == spec })?.title else {
            return []
        }
        return title.map { String($0) }
    }
}

extension AppDelegate {
    /// ADR 0083 voice confirmation: a card voice may answer is spoken while listening, and the next words answer
    /// it through the pop-up's own reply path (ConfirmWiring → the card model, which decides).
    fileprivate func connectVoiceCards(_ ptt: PTTWiring) {
        guard let confirm else { return }
        confirm.connectVoice(
            ask: { [weak ptt] ask in ptt?.askCard(ask) }, gone: { [weak ptt] in ptt?.cardGone() })
        ptt.model.cardAsk = { [weak confirm] in MainActor.assumeIsolated { confirm?.voiceAsk } }
        ptt.model.answerCard = { [weak confirm] card, yes in
            MainActor.assumeIsolated { confirm?.answerSpoken(card: card, yes) ?? false }
        }
    }
}
