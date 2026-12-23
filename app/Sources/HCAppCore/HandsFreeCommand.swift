/// Hands-free listening (ADR 0068, 2026-12-23 amendment): what one spoken utterance's final transcript is. The
/// transcript is the user's intent, untrusted and never authority: a `.task` goes through the task bar's one
/// submit path and the brain's gate like typing; `.stop` only reaches the menu's own Stop (which can only stop);
/// `.stopListening` only turns the mic off. Matching is on the cleaned text (controls and bidi dropped,
/// `TaskInput.clean`), case- and punctuation-insensitive, and only for the whole utterance: "stop the music" is a
/// task, "stop" alone is the command.
///
/// Wake-word seam (not built): a later "Atlas, …" requirement would go in `classify`, before the commands, so an
/// utterance without it is `.ignore`.
public enum HandsFreeCommand: Equatable, Sendable {
    /// Submit it as the next task (cleaned).
    case task(String)
    /// Stop the running task: the menu's Stop.
    case stop
    /// Turn listening off.
    case stopListening
    /// Noise or filler: nothing is sent. `words` counts the real words heard (0: silent ignore).
    case ignore(words: Int)

    /// Words alone that mean Stop.
    public static let stopWords: Set<String> = ["stop", "cancel"]
    /// Phrases alone that turn listening off.
    public static let stopListeningPhrases: Set<String> = [
        "stop listening", "stop listening please", "please stop listening",
    ]
    /// Sounds that are not words: dropped before counting.
    public static let fillers: Set<String> = [
        "um", "uh", "uhm", "umm", "erm", "er", "ah", "oh", "hmm", "hm", "mm", "mhm", "mmm", "huh",
    ]
    /// A task needs at least this many real words (a single word is too easily noise or the speakers).
    public static let minWords = 2

    public static func classify(_ transcript: String) -> HandsFreeCommand {
        let cleaned = TaskInput.clean(transcript)
        let words = normalisedWords(cleaned)
        let real = words.filter { !fillers.contains($0) }
        let phrase = real.joined(separator: " ")
        if real.count == 1, stopWords.contains(phrase) { return .stop }
        if stopListeningPhrases.contains(phrase) { return .stopListening }
        if real.count < minWords { return .ignore(words: real.count) }
        return .task(cleaned)
    }

    /// Lowercased words with surrounding punctuation trimmed; empty pieces dropped.
    static func normalisedWords(_ text: String) -> [String] {
        text.lowercased().split(whereSeparator: { $0.isWhitespace }).map { word in
            String(word.unicodeScalars.filter { !Self.punctuation($0) }.map(Character.init))
        }.filter { !$0.isEmpty }
    }

    private static func punctuation(_ scalar: Unicode.Scalar) -> Bool {
        let props = scalar.properties
        switch props.generalCategory {
        case .otherPunctuation, .initialPunctuation, .finalPunctuation, .openPunctuation, .closePunctuation,
            .dashPunctuation, .connectorPunctuation:
            return true
        default: return false
        }
    }
}
