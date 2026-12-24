/// Hands-free listening (ADR 0068, 2026-12-23 amendment): what one spoken utterance's final transcript is. The
/// transcript is the user's intent, untrusted and never authority: a `.task` goes through the task bar's one
/// submit path and the brain's gate like typing; `.stop` only reaches the menu's own Stop (which can only stop);
/// `.stopListening` only turns the mic off. Matching is on the cleaned text (controls and bidi dropped,
/// `TaskInput.clean`), case- and punctuation-insensitive, and only for the whole utterance: "stop the music" is a
/// task, "stop" alone is the command.
///
/// No wake word, ever (human 2026-12-24, docs/general-agent.md § 3/§ 6; ADR 0068 amendment 2026-12-24): the name is
/// never required. With no task running a spoken request is a new task; while one runs, everything said joins it
/// as a follow-up (`.followUp`: a correction, an addition, "instead …", "no, …" or a new step; the model decides
/// which), never a replacement. A leading name ("Atlas, …", "hey Atlas …") is optional and dropped. "stop" and
/// "stop listening" work the same in every state. Whether speech is meant for Atlas at all is PTTModel's
/// `addressedToAtlas` seam (Phase A: everything is).
public enum HandsFreeCommand: Equatable, Sendable {
    /// Submit it as the next task (cleaned).
    case task(String)
    /// Stop the running task: the menu's Stop.
    case stop
    /// Turn listening off.
    case stopListening
    /// Noise or filler: nothing is sent. `words` counts the real words heard (0: silent ignore).
    case ignore(words: Int)
    /// A task is running: the words join it as a follow-up (cleaned, the name dropped).
    case followUp(String)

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

    /// Leading words that may come before the name ("hey Atlas", "ok Atlas").
    static let namePrefixes: Set<String> = ["hey", "ok", "okay"]

    public static func classify(_ transcript: String, taskRunning: Bool = false, name: String = "Atlas")
        -> HandsFreeCommand
    {
        let cleaned = TaskInput.clean(transcript)
        let words = normalisedWords(cleaned)
        var real = words.filter { !fillers.contains($0) }
        let named = stripName(&real, name: name)
        let phrase = real.joined(separator: " ")
        if real.count == 1, stopWords.contains(phrase) { return .stop }
        if stopListeningPhrases.contains(phrase) { return .stopListening }
        if real.count < minWords { return .ignore(words: real.count) }
        let text = named ? dropName(cleaned, name: name) : cleaned
        return taskRunning ? .followUp(text) : .task(text)
    }

    /// Removes a leading "[hey|ok|okay] <name>" from the words; true when it was there.
    static func stripName(_ words: inout [String], name: String) -> Bool {
        let target = name.lowercased()
        var index = 0
        if words.count > 1, namePrefixes.contains(words[0]), words[1] == target {
            index = 2
        } else if words.first == target {
            index = 1
        }
        guard index > 0 else { return false }
        words.removeFirst(index)
        return true
    }

    /// The task text without its leading name and the punctuation right after it ("Atlas, open Notes" → "open Notes").
    static func dropName(_ text: String, name: String) -> String {
        let lower = text.lowercased()
        guard let range = lower.range(of: name.lowercased()) else { return text }
        let after = text[range.upperBound...].drop { $0 == "," || $0 == ":" || $0.isWhitespace || $0 == "." }
        return after.isEmpty ? text : String(after)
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
