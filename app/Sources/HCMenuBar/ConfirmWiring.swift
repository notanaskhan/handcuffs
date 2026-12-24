import AppKit
import HCAppCore
import HCAppUI

/// F153 (contract § 1.4, Rev 2.1 R8; ADR 0053): joins the host's confirm events to the pop-up. All decisions are
/// in HCAppCore (`ConfirmDriver`, `ConfirmCardModel`, `ClickGate`); this only connects them:
/// - the host's `onConfirm` → the driver (a `hideAll` orders the panel out inside the same call);
/// - the renderer's accepted clicks and visibility → the driver;
/// - the driver's lines → `SessionHost.sendConfirm` (never `submit`, never the task bar or push-to-talk);
/// - a card the driver refuses → the host's Stop (like any invalid brain line);
/// - the task bar (and so push-to-talk, which submits through it) refuses submits while a card is up.
@MainActor
final class ConfirmWiring {
    let renderer = ConfirmRenderer()
    let driver: ConfirmDriver

    init(host: SessionHost, bar: TaskBarModel) {
        let renderer = renderer
        driver = ConfirmDriver(
            shell: renderer, clock: DispatchScheduler(queue: .main),
            send: { [weak host] in host?.sendConfirm($0) ?? false },
            onInvalid: { [weak host] in host?.stop() })
        let driver = driver
        renderer.onClick = { button, epoch in driver.clicked(button, epoch: epoch) }
        renderer.onVisible = { visible in driver.visible(visible) }
        host.onConfirm = { event in MainActor.assumeIsolated { driver.handle(event) } }
        bar.cardUp = { MainActor.assumeIsolated { driver.cardUp } }
    }

    /// ADR 0083 voice confirmation: a card voice may answer is told to `ask` (spoken while listening); `gone`
    /// when the card is answered or closed. Voice answers only through `answerSpoken` (the model decides).
    func connectVoice(ask: @escaping (VoiceConfirm.Ask) -> Void, gone: @escaping () -> Void) {
        driver.onVoiceCard = ask
        driver.onCardGone = gone
        driver.appName = { id in  // MEDIUM: the bundle's own name, not window text
            NSWorkspace.shared.urlForApplication(withBundleIdentifier: id).map {
                FileManager.default.displayName(atPath: $0.path).replacingOccurrences(of: ".app", with: "")
            }
        }
    }

    var voiceAsk: VoiceConfirm.Ask? { driver.voiceAsk }

    func answerSpoken(card: String, _ yes: Bool) -> Bool { driver.spoken(card: card, yes) }
}
