import AppKit
import HCAppCore
import HCAppUI

/// F120 (contract § 0.3; ADR 0057): connects the Live panel to the host. Every decision is in
/// `HCAppCore.LiveSwitchModel` (the click rule, the explanation, the grant); this only forwards presses and
/// snapshots and performs the model's two effects: `goLive` (a grant for the next spawn) and `stop`.
@MainActor
final class LiveWiring {
    let model: LiveSwitchModel
    let panel = LivePanel()
    private weak var host: SessionHost?

    init(host: SessionHost, store: LiveExplanationStore = DefaultsExplanationStore()) {
        self.host = host
        model = LiveSwitchModel(store: store)
        let handle: (LiveClick.Press?, LiveClick.Press) -> Void = { [weak self] down, up in
            self?.pressed(down, up)
        }
        panel.toggle.onPress = handle
        panel.turnOn.onPress = handle
        panel.onCancel = { [weak self] in
            self?.model.cancel()
            self?.render()
        }
    }

    /// The menu's "Live switch…": shows the panel (never sets Live).
    func open() {
        render()
        panel.present()
    }

    func snapshot(_ snapshot: SessionHost.Snapshot) {
        model.snapshot(snapshot)
        render()
    }

    private func pressed(_ down: LiveClick.Press?, _ up: LiveClick.Press) {
        for effect in model.click(down: down, up: up) {
            switch effect {
            case .goLive(let grant): host?.goLive(grant)
            case .stop: host?.stop()
            }
        }
        render()
    }

    private func render() { panel.render(model) }
}
