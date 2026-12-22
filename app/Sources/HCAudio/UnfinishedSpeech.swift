import Foundation

/// Hands-free (ADR 0068, 2026-12-23 amendment): whether the words heard so far sound unfinished, so the pause
/// detector waits `EndpointConfig.unfinishedEndpointAfter` instead of committing at the shorter endpoint. Only a
/// timing hint: it never changes the text and authorises nothing. The transcript is untrusted; this only reads its
/// last word.
public enum UnfinishedSpeech {
    /// Words that usually continue a request when they end it. Tune here.
    public static let continuationWords: Set<String> = [
        "and", "then", "to", "the", "a", "an", "so", "but", "or", "with", "for", "of", "in", "on", "at",
        "into",
        "from", "my", "your", "that", "if", "because", "also", "plus",
    ]

    /// Trailing punctuation that marks an unfinished clause.
    static let continuationMarks: Set<Character> = [",", ";", ":", "-", "–", "—", "…"]

    public static func isUnfinished(_ text: String) -> Bool {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let last = trimmed.last else { return false }
        if continuationMarks.contains(last) { return true }
        if trimmed.hasSuffix("...") { return true }
        let word = trimmed.split(whereSeparator: { $0.isWhitespace }).last.map(String.init) ?? ""
        let bare = word.lowercased().trimmingCharacters(in: .punctuationCharacters)
        // A sentence-ending mark after the word ("… and.") is the recognizer's guess; the word still decides.
        return continuationWords.contains(bare)
    }
}
