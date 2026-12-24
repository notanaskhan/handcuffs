import Foundation

/// ADR 0083 voice confirmation (docs/general-agent.md § 7 "ask by voice"): a must-approve card for a send or a
/// delete (the gate's send and delete rows, nothing else) is also asked out loud while listening is on; a spoken
/// yes or no answers it like the card's buttons (`ConfirmCardModel.spoken`, the one place replies are built).
/// The card stays up for a click. Money, grants, quitting, overwrites, anything with hidden reasons
/// (`moreWhy`) and heads-up cards are never answered by voice: payment is always the human's (§ 7). The answer
/// words are a short closed set (a closed answer, not a command grammar); the user's language's plain yes / no
/// are in it.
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

    /// A card voice may answer, as the voice side sees it: its id and the two ways of asking.
    public struct Ask: Sendable, Equatable {
        public let card: String
        public let question: String
        public let again: String
    }

    public static func ask(_ show: AppChannelCodec.ConfirmShow) -> Ask? {
        guard let first = question(show), let second = question(show, again: true) else { return nil }
        return Ask(card: show.card, question: first, again: second)
    }

    /// The gate's send row (its rule and name-floor ids).
    public static let sendRules: Set<String> = [
        "always_confirm.send", "name_floor.send", "name_floor.submit",
    ]
    /// The gate's delete row (a delete control, a files trash of more than 10 items).
    public static let deleteRules: Set<String> = ["always_confirm.delete", "name_floor.delete"]

    /// Spoken yes (whole utterance, normalised: lowercase, no punctuation; a leading name dropped).
    public static let yesPhrases: Set<String> = [
        "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "go ahead", "go", "do it", "send", "send it",
        "yes send it", "yes please", "yes go ahead", "confirm", "delete", "delete it", "yes delete it",
        "si", "sí", "oui", "ja", "sim", "sì", "да", "はい", "是", "نعم", "हाँ", "haan",
    ]
    /// Spoken no.
    public static let noPhrases: Set<String> = [
        "no", "nope", "cancel", "stop", "dont", "don't", "do not", "no thanks", "no cancel", "wait",
        "not now",
        "non", "nein", "não", "nao", "нет", "いいえ", "不", "لا", "नहीं", "nahi",
    ]

    /// What this card asks, or nil when voice may not answer it.
    public static func kind(_ show: AppChannelCodec.ConfirmShow) -> Kind? {
        guard show.tier == .must, show.moreWhy == 0, !show.why.isEmpty else { return nil }
        let rules = Set(show.why.map(\.ruleID))
        guard rules.isSubset(of: sendRules.union(deleteRules)) else { return nil }
        return rules.isDisjoint(with: sendRules) ? .delete : .send
    }

    /// The spoken question. The app name is the card's escaped untrusted field, capped.
    public static func question(_ show: AppChannelCodec.ConfirmShow, again: Bool = false) -> String? {
        guard let kind = kind(show) else { return nil }
        let app = AppText.sanitise(show.appName, max: 40)
        let place = app.isEmpty ? "" : " in \(app)"
        let ask =
            switch kind {
            case .send: "Send this\(place)? Say yes or no."
            case .delete: "Delete this\(place)? Say yes or no."
            }
        return again ? "Sorry, I didn't catch that. \(ask)" : ask
    }

    public static func answer(_ transcript: String, name: String = AgentName.current) -> Answer {
        var words = HandsFreeCommand.normalisedWords(TaskInput.clean(transcript))
            .filter { !HandsFreeCommand.fillers.contains($0) }
        _ = HandsFreeCommand.stripName(&words, name: name)
        guard !words.isEmpty else { return .nothing }
        let phrase = words.joined(separator: " ")
        if yesPhrases.contains(phrase) { return .yes }
        if noPhrases.contains(phrase) { return .no }
        return .unclear
    }
}
