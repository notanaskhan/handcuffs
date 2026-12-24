/// F153 (contract § 1.4, Rev 2 R3/R8; ADR 0053): joins the host's confirm events, the card model, the panel
/// (`ConfirmShell`: HCAppUI's renderer in the app, a fake in tests) and the channel. Confined to the main queue.
///
/// - A `hideAll` (every stop path: the menu's Stop runs it before the stop byte; `ended`; a gone tree; quit)
///   orders the panel out synchronously, inside the same call, and sends nothing.
/// - Time is the host's clock and scheduler: a tick at the must-approve limit and at each arming point.
/// - A second card while one is up, or a card the model refuses, is a brain bug: `onInvalid` (the host's Stop).
@MainActor
public protocol ConfirmShell: AnyObject {
    func present(_ card: ConfirmCardModel.Card)
    func redraw(_ card: ConfirmCardModel.Card)
    func hide()
}

@MainActor
public final class ConfirmDriver {
    public let model = ConfirmCardModel()
    let shell: ConfirmShell
    let clock: Scheduler & HostClock
    let send: (AppChannelCodec.AppMessage) -> Bool
    let onInvalid: () -> Void
    private var timers: [Cancellable] = []

    public init(
        shell: ConfirmShell, clock: Scheduler & HostClock,
        send: @escaping (AppChannelCodec.AppMessage) -> Bool,
        onInvalid: @escaping () -> Void
    ) {
        self.shell = shell
        self.clock = clock
        self.send = send
        self.onInvalid = onInvalid
    }

    /// For the task bar and push-to-talk: nothing is submitted while a card is up.
    public var cardUp: Bool { model.isUp }
    /// ADR 0083: told the question when a card voice may answer is shown (the wiring speaks it while listening).
    public var onVoiceCard: ((VoiceConfirm.Ask) -> Void)?
    /// ADR 0083: the card is gone (answered, closed, stopped): a question still being spoken stops.
    public var onCardGone: (() -> Void)?

    /// ADR 0083 security pass MEDIUM: the app's name from its bundle, spoken in preference to the card's field.
    public var appName: ((String) -> String?)?

    /// ADR 0083: the up, unanswered card voice may answer, or nil.
    public var voiceAsk: VoiceConfirm.Ask? {
        guard let card = model.card, !card.answered else { return nil }
        return VoiceConfirm.ask(card.show, appName: appName?(card.show.bundleID))
    }

    /// ADR 0083: a spoken yes / no for card `id` (the model decides whether it may answer); true when sent.
    public func spoken(card id: String, _ yes: Bool) -> Bool {
        let effects = model.spoken(card: id, yes)
        perform(effects)
        return !effects.isEmpty
    }

    public func handle(_ event: ConfirmEvent) {
        switch event {
        case .show(let show):
            perform(model.show(show, now: clock.now))
            if let card = model.card {
                schedule(after: Double(card.show.limitMs) / 1000)
                if card.show == show, let ask = voiceAsk { onVoiceCard?(ask) }
            }
        case .close(let card, let reason): perform(model.close(card: card, reason: reason))
        case .hideAll: perform(model.hideAll())
        }
    }

    /// The panel's occlusion state changed.
    public func visible(_ visible: Bool) {
        perform(model.visibility(visible, now: clock.now))
        if visible, model.card?.visible == true { schedule(after: ConfirmCardModel.armSeconds) }
    }

    /// A click `ClickGate` accepted.
    public func clicked(_ button: ConfirmCardModel.Button, epoch: Int) {
        perform(model.answer(button, epoch: epoch))
    }

    func tick() {
        perform(model.tick(now: clock.now))
    }

    private func schedule(after seconds: Double) {
        timers.append(
            clock.after(seconds) { [weak self] in
                MainActor.assumeIsolated { self?.tick() }  // the scheduler runs on the host's queue: main
            })
    }

    private func perform(_ effects: [ConfirmCardModel.Effect]) {
        for effect in effects {
            switch effect {
            case .present:
                if let card = model.card { shell.present(card) }
            case .redraw:
                if let card = model.card { shell.redraw(card) }
                if model.card?.answered == true { onCardGone?() }
            case .hide:
                for timer in timers { timer.cancel() }
                timers.removeAll()
                shell.hide()
                onCardGone?()
            case .send(let message): _ = send(message)
            case .invalid: onInvalid()
            }
        }
    }
}
