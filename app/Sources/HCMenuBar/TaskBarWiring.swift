import AppKit
import HCAppCore
import HCAppUI

/// F180: joins the task bar's model (HCAppCore) to its panel (HCAppUI), the host and the shortcut. All
/// decisions are in HCAppCore; this only forwards events and renders. The bar's Stop is the same `stop` closure
/// the menu's Stop item calls (I2). Opening captures the frontmost app before the panel is shown (I8).
@MainActor
final class TaskBarWiring: NSObject, NSWindowDelegate {
    let model: TaskBarModel
    let driver: TaskBarDriver
    let renderer: TaskBarRenderer
    let workspace: TaskWorkspace
    private(set) var hotkeys: HotkeyController?

    init(host: SessionHost, workspace: TaskWorkspace, selfIDs: Set<String>, stop: @escaping () -> Void) {
        self.workspace = workspace
        let model = TaskBarModel(workspace: workspace, ids: RandomTaskIDs(), selfIDs: selfIDs)
        self.model = model
        let panel = TaskBarPanel()
        var present: (TaskBarModel.Effect) -> Void = { _ in }
        driver = TaskBarDriver(model: model, stop: stop, host: host) { present($0) }
        let driver = driver
        var refresh: () -> Void = {}
        let actions = TaskBarActions(
            handle: { action in
                driver.handle(action)
                refresh()
            },
            edited: { model.edit($0) },
            escape: {
                driver.perform(model.escape())
                refresh()
            })
        renderer = TaskBarRenderer(panel: panel, actions: actions)
        super.init()
        panel.delegate = self
        panel.keyAllowed = { [weak model] in model?.keyAllowed ?? true }  // F120
        present = { [weak self] effect in self?.present(effect) }
        refresh = { [weak self] in self?.render() }
    }

    /// F102: on the app's one registrar, with push-to-talk's current key reserved (read on every change).
    func startHotkey(
        registrar: HotkeyRegistrar, store: SettingsStore, pushToTalk: @escaping () -> HotkeySpec?
    ) {
        let hotkeys = HotkeyController(
            registrar: registrar, store: store, role: .taskBar,
            reserved: { ReservedKeys(pushToTalk: pushToTalk()) },
            onPress: { [weak self] in self?.hotkeyPressed() })
        self.hotkeys = hotkeys
        hotkeys.start()
    }

    /// The menu's "Type a task…", with the frontmost app captured when the menu opened.
    func openFromMenu(captured: TaskApp?) {
        driver.perform(model.open(captured: captured))
        render()
    }

    private func hotkeyPressed() {
        let captured = workspace.frontmost()  // before anything is shown
        driver.perform(model.hotkey(captured: captured, isKey: renderer.panel.isKeyWindow))
        render()
    }

    func snapshot(_ snapshot: SessionHost.Snapshot) {
        model.snapshot(snapshot)
        driver.perform(model.flushQueued())  // fix-actions: a task typed while starting goes once ready
        driver.perform(model.yieldKey(isKey: renderer.panel.isKeyWindow))  // F120: Live acting → not key
        render()
    }

    func task(_ event: TaskEvent) {
        model.task(event)
        render()
    }

    func quit() { hotkeys?.quit() }

    private func present(_ effect: TaskBarModel.Effect) {
        switch effect {
        case .show, .focus: renderer.panel.present()
        case .showPassive: renderer.panel.presentPassive()  // F120: never key while Live is acting
        case .hide: renderer.panel.dismiss()
        case .send, .stop, .resumeLive: break
        }
    }

    func render() { renderer.render(TaskBarViewModel(model)) }

    func windowDidResignKey(_ notification: Notification) {
        driver.perform(model.close())
    }
}
