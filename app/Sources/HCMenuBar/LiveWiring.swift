import AppKit
import HCAppCore
import HCAppUI

/// F120 (contract § 0.3; ADR 0058, ADR 0063): connects the Live panel to the host. Every decision is in
/// `HCAppCore.LiveSwitchModel` (the launch grant, the click rule); this only forwards presses and snapshots and
/// performs the model's two effects: `goLive` (the session's grant) and `rehearsal`. It is made before the host's
/// first spawn, so the launch grant makes the first tree Live.
@MainActor
final class LiveWiring {
    let model = LiveSwitchModel()
    let panel = LivePanel()
    private weak var host: SessionHost?

    init(host: SessionHost) {
        self.host = host
        panel.toggle.onPress = { [weak self] down, up in
            guard let self else { return }
            perform(model.click(down: down, up: up))
        }
        perform(model.launch())
    }

    /// The menu's "Switch to …": shows the panel (never sets anything).
    func open() {
        render()
        panel.present()
    }

    /// ADR 0063 amendment: a paused Live whose cause is gone asks again by itself. Performed on the next turn
    /// of the main queue, never inside the host's own publish.
    func snapshot(_ snapshot: SessionHost.Snapshot) {
        model.snapshot(snapshot)
        render()
        guard snapshot.livePause == .resumable else { return }
        Task { @MainActor [weak self] in
            guard let self else { return }
            perform(model.autoResume())
        }
    }

    /// ADR 0063 amendment: a task was sent while Live was paused (the task bar's `.resumeLive`).
    func resumeForTask() {
        Task { @MainActor [weak self] in
            guard let self else { return }
            perform(model.resumeForTask())
        }
    }

    private func perform(_ effects: [LiveSwitchModel.Effect]) {
        for effect in effects {
            switch effect {
            case .goLive(let grant): host?.goLive(grant)
            case .rehearsal: host?.goRehearsal()
            }
        }
        render()
    }

    private func render() { panel.render(model) }
}
