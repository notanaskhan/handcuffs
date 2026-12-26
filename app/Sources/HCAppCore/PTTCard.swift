import Foundation

/// ADR 0083 voice confirmation, the listening side (with the 2026-12-24 security pass). While a card voice may
/// answer is up (`cardAsk`: a must-approve send naming its recipient, or a files trash with its count; never money
/// or a generic Submit):
/// - it is asked out loud only with echo cancellation on (`cardShown`); with the raw mic Housefly says to click the
///   card and no spoken answer is taken (B2);
/// - only an utterance that started after the question ended may answer it: the one open while it was spoken is
///   cancelled at its end and never answers (B1, MEDIUM: a card that was never asked takes no answer);
/// - a final that is Housefly's own words (`ReplyEcho`) is dropped (B1);
/// - the answer is a deliberate phrase naming the action ("send it", "delete it"; B2) or a no; anything else re-asks
///   once (`askAgain`), a second miss answers no. Silence or filler does nothing; "stop listening" keeps its
///   meaning. The answer is bound to the card id (MEDIUM). The card stays up for a click throughout. The seams are
///   closures, so no voice file names the pop-up (guardrail G-C1).
struct AskedCard: Equatable {
    let card: String
    /// When the question (or its re-ask) ended; nil while it is being spoken.
    var endedAt: Double?
}

extension PTTModel {
    /// Misses allowed before the card is answered no: one re-ask.
    public static let cardMissesAllowed = 1
    /// How long the caption with the answer words stays (the card's own limit).
    public static let cardHintSeconds = 30.0

    public enum CardSpeech: Sendable, Equatable {
        /// Ask this; the next utterance after it may answer.
        case question(String)
        /// Say this; the card is clicked (no echo cancellation).
        case clickOnly(String)
    }

    /// A card voice may answer was shown: what Housefly says, or nil while listening is off.
    public func cardShown(_ ask: VoiceConfirm.Ask) -> CardSpeech? {
        guard handsFree else { return nil }
        cardMisses = nil
        guard echo.cancelled else {
            asked = nil
            return .clickOnly(AppText.cardClickOnly)
        }
        asked = AskedCard(card: ask.card, endedAt: nil)
        bar.voiceHint = TaskBarModel.VoiceHint(text: ask.caption, until: now() + Self.cardHintSeconds)
        return .question(ask.question)
    }

    /// The question stopped being spoken (it ended, or was cut off).
    func questionEnded() {
        guard echo.question != nil else { return }
        echo.question = nil
        if asked?.endedAt == nil { asked?.endedAt = now() }
    }

    /// The final transcript `said`, as a card's answer; nil when no card voice may answer is up, or the mic can't
    /// take a spoken answer (the usual path then refuses the submit while the card is up).
    func cardAnswer(_ said: String) -> [TaskBarModel.Effect]? {
        guard handsFree, let ask = cardAsk?() else { return nil }
        if case .stopListening = HandsFreeCommand.classify(said) { return nil }
        guard echo.cancelled, let asked, asked.card == ask.card else { return nil }
        // B1: an utterance open while the question was spoken never answers it
        guard let ended = asked.endedAt, let began = utteranceStartedAt, began >= ended else { return [] }
        if let reply = echo.reply, reply.judge(ReplyEcho.words(said)) == .echo { return [] }  // its own words
        let answer = VoiceConfirm.answer(said, kind: ask.kind)
        switch answer {
        case .nothing:
            return []
        case .yes, .no:
            let yes = answer == .yes
            if answerCard?(ask.card, yes) == true {
                cardMisses = nil
                self.asked = nil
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
            bar.voiceHint = TaskBarModel.VoiceHint(text: ask.caption, until: now() + Self.cardHintSeconds)
            askAgain?(ask)
            return []
        }
        cardMisses = nil
        asked = nil
        _ = answerCard?(ask.card, false)
        hint(AppText.cardGaveUp)
        return []
    }
}
