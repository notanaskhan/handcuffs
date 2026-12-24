/// F153 (docs/sprints/F153.md § 1.4, Rev 2 R2/R3/R8; ADR 0053): the confirmation pop-up's state, without AppKit.
/// Confined to the main queue like the host. Every event takes the time (seconds, monotonic) and returns the
/// effects to perform; nothing here shows a window or writes a line itself.
///
/// - One card at a time. A second `confirm_show` while one is up is a brain bug: the shown card is answered
///   `cancel`, both are hidden, and the line is reported invalid (fail closed).
/// - A card arms `armSeconds` after the panel is first visible, and again after every re-show: being hidden
///   disarms it at once and moves the arm epoch, so a click that began before is never an answer. Epochs
///   never repeat across cards, so a press from the last card never answers the next one.
/// - `answer` is the only way a reply is made, and only for an armed, visible, unanswered card, with the button
///   its tier shows (must: Yes / No; heads-up: Now / Cancel). One reply per card. The model's own must-approve
///   expiry replies `expired`; a heads-up never does (the brain's countdown decides).
/// - `hideAll` (every stop path, `ended`, a lost tree, quit) clears everything and sends nothing: the brain
///   cancels on its own stop. A `confirm_close` for the card hides it; one with reason `stopped` hides all.
public final class ConfirmCardModel {
    public static let armSeconds = 0.6  // ARM_MS = 600: above the brain's ARM_S = 0.5 (R14 b)

    public enum Button: String, Sendable, Equatable, CaseIterable {
        case yes, no, now, cancel
    }

    public enum Effect: Sendable, Equatable {
        case present(AppChannelCodec.ConfirmShow)
        case hide
        case send(AppChannelCodec.AppMessage)
        case redraw
        case invalid
    }

    public struct Card: Sendable, Equatable {
        public let show: AppChannelCodec.ConfirmShow
        public let presentedAt: Double
        public internal(set) var visible = false
        public internal(set) var shownAt: Double?
        public internal(set) var epoch = 0
        public internal(set) var armed = false
        public internal(set) var answered = false

        public var buttons: [Button] { show.tier == .must ? [.yes, .no] : [.now, .cancel] }
    }

    public private(set) var card: Card?
    /// Strictly increasing for the model's whole life, never reset per card (security review MEDIUM): a
    /// press begun on one card can never carry the epoch another card is armed in.
    private var lastEpoch = 0

    public init() {}

    public var isUp: Bool { card != nil }

    /// The epoch a click must carry from its mouse-down to its mouse-up, or nil when nothing can be answered.
    public var armedEpoch: Int? {
        guard let card, card.armed, card.visible, !card.answered else { return nil }
        return card.epoch
    }

    public func show(_ show: AppChannelCodec.ConfirmShow, now: Double) -> [Effect] {
        if let current = card {
            card = nil
            let cancel: [Effect] = current.answered ? [] : [.send(reply(current, .cancel))]
            return cancel + [.hide, .invalid]
        }
        card = Card(show: show, presentedAt: now)
        return [.present(show)]
    }

    /// The panel's occlusion state: on screen (`true`) or not.
    public func visibility(_ visible: Bool, now: Double) -> [Effect] {
        guard var current = card, current.visible != visible, !current.answered else { return [] }
        current.visible = visible
        current.armed = false
        lastEpoch += 1
        current.epoch = lastEpoch
        if visible { current.shownAt = now }
        card = current
        let state: AppChannelCodec.ViewState = visible ? .shown : .hidden
        return [.send(.confirmView(card: current.show.card, state: state)), .redraw]
    }

    /// Time passing: the must-approve expiry, then arming.
    public func tick(now: Double) -> [Effect] {
        guard var current = card, !current.answered else { return [] }
        if current.show.tier == .must && now - current.presentedAt >= Double(current.show.limitMs) / 1000 {
            current.answered = true
            card = current
            return [.send(reply(current, .expired)), .redraw]
        }
        if current.visible, !current.armed, let at = current.shownAt, now - at >= Self.armSeconds {
            current.armed = true
            card = current
            return [.redraw]
        }
        return []
    }

    /// A button's click, already checked by `ClickGate` (same button, inside, real, both events armed).
    public func answer(_ button: Button, epoch: Int) -> [Effect] {
        guard var current = card, armedEpoch == epoch, current.buttons.contains(button) else { return [] }
        current.answered = true
        card = current
        let answer: AppChannelCodec.ReplyAnswer =
            switch button {
            case .yes: .yes
            case .no: .no
            case .now: .now
            case .cancel: .cancel
            }
        return [.send(reply(current, answer)), .redraw]
    }

    /// ADR 0083: a spoken answer, only for a card voice may answer (`VoiceConfirm.kind`: a must-approve send or
    /// delete). A yes needs the card armed and visible, like a click (the brain's own dwell, r4); a no only an
    /// unanswered card. One reply per card, as for clicks.
    public func spoken(card id: String, _ yes: Bool) -> [Effect] {
        guard var current = card, current.show.card == id, !current.answered,
            VoiceConfirm.ask(current.show) != nil
        else { return [] }
        if yes && armedEpoch == nil { return [] }
        current.answered = true
        card = current
        return [.send(reply(current, yes ? .yes : .no)), .redraw]
    }

    public func close(card id: String, reason: AppChannelCodec.CloseReason) -> [Effect] {
        if reason == .stopped { return hideAll() }
        guard card?.show.card == id else { return [] }
        card = nil
        return [.hide]
    }

    public func hideAll() -> [Effect] {
        guard card != nil else { return [] }
        card = nil
        return [.hide]
    }

    private func reply(_ card: Card, _ answer: AppChannelCodec.ReplyAnswer) -> AppChannelCodec.AppMessage {
        .confirmReply(
            card: card.show.card, actionID: card.show.actionID, decisionID: card.show.decisionID,
            answer: answer)
    }
}
