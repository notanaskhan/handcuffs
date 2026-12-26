import Foundation

/// ADR 0083 voice confirmation (docs/general-agent.md § 7 "ask by voice"), with the 2026-12-24 security pass: a
/// must-approve card for a send that names its recipient, or a files trash with its count, is also asked out loud
/// while listening is on with echo cancellation; a deliberate spoken phrase naming the action ("send it", "delete
/// it") or a no answers it like the card's buttons (`ConfirmCardModel.spoken`, the one place replies are built).
/// The card stays up for a click. Money, grants, quitting, overwrites, a generic Submit, hidden reasons
/// (`moreWhy`), heads-up cards, and sends without a named recipient are never answered by voice: payment is
/// always the human's (§ 7). The answer phrases are a short closed set (a closed answer, not a command grammar).
public enum VoiceConfirm {
    public enum Kind: Sendable, Equatable {
        case send, delete
    }

    public enum Answer: Sendable, Equatable {
        case yes, no
        /// Words that are neither: ask once more, then cancel.
        case unclear
        /// No real words (silence, filler): nothing happens.
        case nothing
    }

    /// A card voice may answer, as the voice side sees it: its id, its kind, the spoken question and re-ask,
    /// and the caption that says the answer words. The spoken lines never contain an answer phrase (security
    /// pass B1): Housefly's own voice can't answer its own question.
    public struct Ask: Sendable, Equatable {
        public let card: String
        public let kind: Kind
        public let question: String
        public let again: String
        public let caption: String
    }

    /// The gate's send row. Not `name_floor.submit` (security pass MEDIUM: a generic Submit can be a checkout).
    public static let sendRules: Set<String> = ["always_confirm.send", "name_floor.send"]
    /// The gate's delete row; voice only for a files trash, whose trusted action line has the count.
    public static let deleteRules: Set<String> = ["always_confirm.delete", "name_floor.delete"]

    /// Security pass B2: only deliberate phrases that name the action, whole utterance, folded like
    /// `ReplyEcho.words` (case, punctuation, diacritics); never a bare "yes" / "ok" / "sure" (a room, a video or
    /// a call says those). English, Spanish, French, German, Italian, Portuguese, Dutch.
    public static let sendPhrases: Set<String> = [
        "send it", "yes send it", "yes send", "send it please", "yes please send it",
        "envialo", "si envialo", "envoie le", "envoiele", "oui envoie le", "oui envoie",
        "schick es", "ja schick es", "ja senden", "invialo", "si invialo", "sim envia",
        "pode enviar",
        "verstuur het", "ja verstuur het", "ja versturen",
    ]
    public static let deletePhrases: Set<String> = [
        "delete it", "yes delete it", "yes delete", "delete them", "yes delete them", "trash them",
        "borralo", "si borralo", "borralos", "supprime le", "supprimele", "oui supprime", "losch es",
        "ja loschen",
        "eliminalo", "si eliminalo", "sim apaga", "verwijder het", "ja verwijderen",
    ]
    /// Spoken no (safe whatever said it: it only cancels).
    public static let noPhrases: Set<String> = [
        "no", "nope", "cancel", "stop", "dont", "do not", "no thanks", "no cancel", "wait", "not now",
        "non", "nein", "nao", "nee", "annulla", "cancela", "annuler", "abbrechen",
    ]
    /// Targets that name a control, not a person or conversation: no voice answer (B3, click only).
    static let genericTargets: Set<String> = [
        "send", "submit", "post", "reply", "all", "message", "messages", "body", "ok", "done", "return",
        "enter",
        "button", "compose", "new", "chat", "text", "type", "a", "write", "input", "field", "box", "here",
        "to",
        "the", "now", "comment", "tweet", "your", "an", "conversation",
    ]

    /// Off until a trusted recipient field exists (see `ask`); tests pass `sendVoice: true` for the phrasing.
    public static let sendVoiceEnabled = false

    /// What this card asks, or nil when voice may not answer it.
    public static func kind(_ show: AppChannelCodec.ConfirmShow) -> Kind? {
        guard show.tier == .must, show.moreWhy == 0, !show.why.isEmpty else { return nil }
        let rules = Set(show.why.map(\.ruleID))
        guard rules.isSubset(of: sendRules.union(deleteRules)) else { return nil }
        return rules.isDisjoint(with: sendRules) ? .delete : .send
    }

    /// The items a files trash moves, from the card's trusted action line (`file trash 14`).
    static func trashCount(_ action: String) -> Int? {
        let words = action.split(separator: " ")
        guard words.count == 3, words[0] == "file", words[1] == "trash", let n = Int(words[2]), n > 0 else {
            return nil
        }
        return n
    }

    /// A card field as it may be spoken: escaped by the brain, sanitised and capped; nil when empty.
    static func spoken(_ field: String, max: Int) -> String? {
        let trimmed = field.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        let text = AppText.sanitise(trimmed, max: max)
        return text == "?" ? nil : text
    }

    /// The recipient: the card's target, unless it only names a control (B3).
    static func recipient(_ show: AppChannelCodec.ConfirmShow) -> String? {
        guard let target = spoken(show.target, max: 40) else { return nil }
        let words = ReplyEcho.words(target).filter { !$0.isEmpty }
        guard !words.isEmpty, !words.allSatisfy({ genericTargets.contains($0) }) else { return nil }
        return target
    }

    /// The card asked by voice, or nil (click only). `appName` is the name read from the app's bundle (preferred
    /// over the card's field, MEDIUM).
    public static func ask(
        _ show: AppChannelCodec.ConfirmShow, appName: String? = nil, sendVoice: Bool = sendVoiceEnabled
    ) -> Ask? {
        guard let kind = kind(show) else { return nil }
        let question: String
        switch kind {
        case .send:
            // re-check (borderline HIGH 2): the card's target is the pressed element's own (untrusted) label,
            // not a recipient ("iMessage", "Aa", "Add a comment…"), so a spoken yes would approve blind. Send
            // cards stay click-only until the brain passes the user-named recipient it verified on screen.
            guard sendVoice, let who = recipient(show) else { return nil }
            let app = (appName.flatMap { spoken($0, max: 30) } ?? spoken(show.appName, max: 30)).map {
                " in \($0)"
            }
            let what = spoken(show.text, max: 30).map { "\u{2018}\($0)\u{2019}" } ?? "this"
            question = "Send \(what) to \(who)\(app ?? "")?"
        case .delete:
            guard let n = trashCount(show.action) else { return nil }
            question = "Move \(n) items to the Trash?"
        }
        let caption = kind == .send ? AppText.cardSaySend : AppText.cardSayDelete
        return Ask(
            card: show.card, kind: kind, question: question,
            again: "Sorry, I didn\u{2019}t catch that. \(question)", caption: caption)
    }

    public static func answer(_ transcript: String, kind: Kind, name: String = AgentName.current) -> Answer {
        var words = ReplyEcho.words(TaskInput.clean(transcript)).filter {
            !$0.isEmpty && !HandsFreeCommand.fillers.contains($0)
        }
        _ = HandsFreeCommand.stripName(&words, name: name)
        guard !words.isEmpty else { return .nothing }
        let phrase = words.joined(separator: " ")
        if (kind == .send ? sendPhrases : deletePhrases).contains(phrase) { return .yes }
        if noPhrases.contains(phrase) { return .no }
        return .unclear
    }
}
