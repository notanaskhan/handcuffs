import AppKit
import HCAppCore
import HCAppUI

/// F101: the AppKit glue. An accessory (menu-bar only) app: one status item whose menu is rebuilt from
/// `MenuModel` every time it opens and whenever the host's snapshot changes. All decisions are in HCAppCore.
/// The host runs on the main queue; nothing here waits on the brain (I3).
/// F180: the task bar (TaskBarWiring). The menu's Stop and the bar's Stop are the same closure; the frontmost
/// app is captured when the menu opens, before "Type a task…" can show anything.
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
    private var capturedAtMenuOpen: TaskApp?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApplication.shared.setActivationPolicy(.accessory)
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem = item
        menu.delegate = self
        item.menu = menu
        let stop: () -> Void = { [weak self] in self?.host?.stop() }  // the one Stop: menu and task bar (I2)
        actions = MenuActions(
            stop: stop,
            retry: { [weak self] in self?.host?.retry() },
            quit: { NSApplication.shared.terminate(nil) },
            openTaskBar: { [weak self] in self?.taskBar?.openFromMenu(captured: self?.capturedAtMenuOpen) },
            shortcut: { [weak self] index in self?.chooseShortcut(index) })
        AppSignals.install { NSApplication.shared.terminate(nil) }
        let info = info
        let host = SessionHost(
            queue: .main, launcher: RealSpawnLauncher(), group: RealGroupControl(),
            scheduler: DispatchScheduler(queue: .main), locate: { BrainLocator.locate(info: info) },
            environment: ProcessInfo.processInfo.environment,
            onChange: { [weak self] snapshot in
                MainActor.assumeIsolated {
                    self?.snapshot = snapshot
                    self?.taskBar?.snapshot(snapshot)
                    self?.render()
                }
            })
        self.host = host
        let selfIDs = Set([Bundle.main.bundleIdentifier, TaskTarget.placeholderID].compactMap { $0 })
        let taskBar = TaskBarWiring(host: host, workspace: workspace, selfIDs: selfIDs, stop: stop)
        self.taskBar = taskBar
        host.onTask = { [weak taskBar] event in MainActor.assumeIsolated { taskBar?.task(event) } }
        taskBar.startHotkey(store: AppSettings())
        render()
        host.start()
    }

    func menuWillOpen(_ menu: NSMenu) { capturedAtMenuOpen = workspace.frontmost() }

    func menuNeedsUpdate(_ menu: NSMenu) { render() }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let host, !quitting else { return quitting ? .terminateLater : .terminateNow }
        quitting = true
        taskBar?.quit()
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

    private func render() {
        guard let actions else { return }
        let rows = (taskBar?.hotkeys?.menuRows ?? []).map {
            MenuModel.ShortcutRow(title: $0.title, checked: $0.checked, enabled: $0.enabled)
        }
        let model = MenuModel(snapshot, build: SigningInfo.line(info: info), shortcuts: rows)
        MenuRenderer.render(model, into: menu, actions: actions)
        if let button = statusItem?.button {
            StatusButtonRenderer.apply(
                StatusButtonRenderer.look(mode: model.mode, phase: model.phase), to: button)
        }
    }
}
