import AppKit
import HCAppCore
import HCAppUI

/// F101: the AppKit glue. An accessory (menu-bar only) app: one status item whose menu is rebuilt from
/// `MenuModel` every time it opens and whenever the host's snapshot changes. All decisions are in HCAppCore.
/// The host runs on the main queue; nothing here waits on the brain (I3).
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private var statusItem: NSStatusItem?
    private let menu = NSMenu()
    private var host: SessionHost?
    private var snapshot = SessionHost.Snapshot.initial
    private var actions: MenuActions?
    private var quitting = false
    private let info = Bundle.main.infoDictionary ?? [:]

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApplication.shared.setActivationPolicy(.accessory)
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem = item
        menu.delegate = self
        item.menu = menu
        let info = info
        let host = SessionHost(
            queue: .main, launcher: RealSpawnLauncher(), group: RealGroupControl(),
            scheduler: DispatchScheduler(queue: .main), locate: { BrainLocator.locate(info: info) },
            environment: ProcessInfo.processInfo.environment,
            onChange: { [weak self] snapshot in
                MainActor.assumeIsolated {
                    self?.snapshot = snapshot
                    self?.render()
                }
            })
        self.host = host
        actions = MenuActions(control: host, quit: { NSApplication.shared.terminate(nil) })
        render()  // the status item shows before any tree exists (a host spawns nothing until start())
        AppSignals.install { NSApplication.shared.terminate(nil) }
        host.start()
    }

    func menuNeedsUpdate(_ menu: NSMenu) { render() }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let host, !quitting else { return quitting ? .terminateLater : .terminateNow }
        quitting = true
        host.quit { _ in
            MainActor.assumeIsolated { NSApplication.shared.reply(toApplicationShouldTerminate: true) }
        }
        return .terminateLater
    }

    private func render() {
        guard let actions else { return }
        let model = MenuModel(snapshot, build: SigningInfo.line(info: info))
        MenuRenderer.render(model, into: menu, actions: actions)
        if let button = statusItem?.button {
            StatusButtonRenderer.apply(
                StatusButtonRenderer.look(mode: model.mode, phase: model.phase), to: button)
        }
    }
}
