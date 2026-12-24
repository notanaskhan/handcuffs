import Foundation

/// ADR 0083 voice confirmation, the listening side: while a card voice may answer is up (`cardAsk`, a
/// must-approve send or delete; never money), a final transcript is its answer before anything else: a spoken yes
/// or no answers it (`answerCard`, the pop-up's one reply path); anything else re-asks once (`askAgain`, spoken by
/// the wiring), and a second miss answers no. Silence or filler does nothing (the card's own 30 s limit still
/// runs). "stop listening" keeps its meaning. The card stays up for a click throughout. Only while listening is
/// on; the seams are closures, so no voice file names the pop-up (guardrail G-C1).
extension PTTModel {
    /// Misses allowed before the card is answered no: one re-ask.
    public static let cardMissesAllowed = 1

    /// The final transcript `said`, as a card's answer; nil when no card voice may answer is up.
    func cardAnswer(_ said: String) -> [TaskBarModel.Effect]? {
        guard handsFree, let ask = cardAsk?() else { return nil }
        if case .stopListening = HandsFreeCommand.classify(said) { return nil }
        let answer = VoiceConfirm.answer(said)
        switch answer {
        case .nothing:
            return []
        case .yes, .no:
            let yes = answer == .yes
            if answerCard?(yes) == true {
                cardMisses = nil
                hint(yes ? AppText.cardYes : AppText.cardNo)
                return []
            }
            return missed(ask)  // not armed yet (a yes faster than the card's dwell): ask again
        case .unclear:
            return missed(ask)
        }
    }

    private func missed(_ ask: VoiceConfirm.Ask) -> [TaskBarModel.Effect] {
        let misses = (cardMisses?.card == ask.card ? cardMisses?.misses ?? 0 : 0) + 1
        guard misses > Self.cardMissesAllowed else {
            cardMisses = (ask.card, misses)
            askAgain?(ask.again)
            return []
        }
        cardMisses = nil
        _ = answerCard?(false)
        hint(AppText.cardGaveUp)
        return []
    }
}
