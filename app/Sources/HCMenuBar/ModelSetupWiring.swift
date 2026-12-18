import AppKit
import HCAppCore
import HCAppUI

/// F154 (docs/sprints/F154.md § 0.11, G-S5): joins model setup's model (HCAppCore) to its panel (HCAppUI), the
/// shared `KeyStore`, the app's settings and the routing file under the user's Application Support folder (the
/// only place that path is built). Keychain calls and file writes run on the setup worker queue, never main.
/// The `resolver` is what the key source asks at every spawn: the saved choice, else the routing file's
/// `[planner] provider` (read-only, strict), else no key.
@MainActor
final class ModelSetupWiring {
    let location: RoutingLocation
    let store: SetupStore
    let resolver: RoutedResolver
    private let keyStore: KeyStore
    private var model: ModelSetupModel?
    private var panel: ModelSetupPanel?

    init(keyStore: KeyStore, settings: SettingsStore) {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
        location = RoutingLocation(base: support?.path ?? NSHomeDirectory() + "/Library/Application Support")
        self.keyStore = keyStore
        let store = SetupStore(settings: settings)
        self.store = store
        let location = location
        resolver = RoutedResolver(
            saved: { store.saved() }, peek: { RoutingPeek.peek(location, files: RealSetupFiles()) })
    }

    func attach(host: SessionHost) {
        let worker = SetupWorker(
            work: DispatchQueue(label: "dev.handcuffs.setup", qos: .userInitiated), deliver: .main)
        let model = ModelSetupModel(
            keyStore: keyStore, writer: RoutingWriter(location: location), store: store, host: host,
            worker: worker)
        var actions = ModelSetupActions()
        actions.chooseProvider = { index in
            guard ModelCatalog.providers.indices.contains(index) else { return }
            model.choose(provider: ModelCatalog.providers[index].id)
        }
        actions.chooseModel = { index in
            guard model.provider.models.indices.contains(index) else { return }
            model.setModel(model.provider.models[index])
        }
        actions.editModel = { model.setModel($0) }
        actions.editAddress = { model.setAddress($0) }
        actions.editKey = { model.setKey($0) }
        actions.save = { model.save() }
        actions.deleteKey = { model.deleteKey() }
        actions.tryAgain = { model.tryAgain() }
        actions.replace = { model.confirmReplace() }
        actions.cancelReplace = { model.cancelReplace() }
        let panel = ModelSetupPanel(actions: actions)
        model.onChange = { [weak self] in MainActor.assumeIsolated { self?.render() } }
        self.model = model
        self.panel = panel
    }

    func open() {
        model?.open()
        render()
        guard let window = panel?.window else { return }
        if !window.isVisible { window.center() }
        window.orderFrontRegardless()  // a non-activating panel: the user's app stays frontmost (G-T5)
        window.makeKey()
    }

    /// The menu's "Try the keychain again" (R-B).
    func tryKeychainAgain() { model?.tryAgain() }

    /// The host's snapshot changed (a task started, Live, a key problem): Save's state may change.
    func refresh() { model?.refresh() }

    private func render() {
        guard let model, let panel else { return }
        panel.render(ModelSetupViewModel(model))
    }
}
