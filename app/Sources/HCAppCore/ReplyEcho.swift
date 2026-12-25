import Foundation

/// ADR 0083 spoken barge-in: is what the mic heard while Housefly speaks the user, or Housefly's own voice that
/// leaked past echo cancellation? Words are compared with the words being spoken (normalised: lowercase, no
/// punctuation or diacritics). Only used while the client's mic cancels echo; with the raw mic every transcript
/// is still dropped while Housefly speaks (PTTSpeak). A transcript is user intent only: the verdict can stop
/// Housefly's speech and nothing else.
public struct ReplyEcho: Sendable, Equatable {
    public enum Verdict: Sendable, Equatable {
        /// No real words yet (silence, filler).
        case nothing
        /// Housefly's own words.
        case echo
        /// The user talking over it: stop speaking, keep listening, treat it as the next input.
        case user
    }

    /// One word alone that always cuts in (closed; "stop" / "cancel" always go through, even if Housefly says them).
    public static let cutIns: Set<String> = ["stop", "cancel", "wait", "pause"]
    /// Words that aren't in the reply needed before the user counts (one stray word is too easily noise).
    public static let minNewWords = 2
    /// Security pass MEDIUM: and at least this many words in all (a short exclamation from a video or a call
    /// doesn't cut Housefly off; a stop word always does).
    public static let minWords = 3
    /// Up to this many words are echo only as a run of the reply in order; longer stretches by overlap.
    static let shortRun = 3
    /// The share of heard words found in the reply above which a longer stretch is echo.
    static let overlap = 0.6

    public let words: [String]

    public init(_ spoken: String) {
        words = Self.words(spoken).filter { !$0.isEmpty }
    }

    /// One normalised token per whitespace-separated word (empty for a word that is only punctuation), so a
    /// count of tokens is a count of the transcript's words.
    public static func words(_ text: String) -> [String] {
        text.split(whereSeparator: { $0.isWhitespace }).map { token(String($0)) }
    }

    static func token(_ word: String) -> String {
        let folded = word.folding(
            options: [.caseInsensitive, .diacriticInsensitive, .widthInsensitive], locale: nil)
        return String(
            String.UnicodeScalarView(
                folded.unicodeScalars.filter {
                    $0.properties.isAlphabetic || $0.properties.numericType != nil
                }))
    }

    /// Judges `heard` (tokens, `words(_:)`), the words beyond those already judged echo.
    public func judge(_ heard: [String]) -> Verdict {
        let real = heard.filter { !$0.isEmpty && !HandsFreeCommand.fillers.contains($0) }
        guard !real.isEmpty else { return .nothing }
        // "stop" / "cancel" always go through
        if real.contains(where: { HandsFreeCommand.stopWords.contains($0) }) { return .user }
        if real.count == 1, Self.cutIns.contains(real[0]) { return .user }
        if real.count <= Self.shortRun {
            if isRun(real) { return .echo }
        } else if overlapShare(real) >= Self.overlap {
            return .echo
        }
        let spoken = Set(words)
        let new = real.filter { !spoken.contains($0) }.count
        return new >= Self.minNewWords && real.count >= Self.minWords ? .user : .nothing
    }

    /// The words appear in the reply, in order, next to each other.
    func isRun(_ heard: [String]) -> Bool {
        guard heard.count <= words.count else { return false }
        return words.indices.contains { start in
            start + heard.count <= words.count && Array(words[start..<start + heard.count]) == heard
        }
    }

    /// The share of heard words that match a reply word (each reply word used once: the recognizer gets some
    /// of the echo wrong, so order isn't required).
    func overlapShare(_ heard: [String]) -> Double {
        var left = words
        var matched = 0
        for word in heard {
            if let index = left.firstIndex(of: word) {
                left.remove(at: index)
                matched += 1
            }
        }
        return Double(matched) / Double(heard.count)
    }

    /// The transcript without its words `from..<upTo` (the echo span), as the user said the rest.
    public static func strip(_ text: String, from: Int, upTo: Int) -> String {
        guard upTo > from else { return text }
        let pieces = text.split(whereSeparator: { $0.isWhitespace })
        let kept = pieces.enumerated().filter { $0.offset < from || $0.offset >= upTo }.map {
            String($0.element)
        }
        return kept.joined(separator: " ")
    }
}
