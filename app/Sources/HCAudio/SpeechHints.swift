import Foundation

/// Words the on-device recognizer should expect (human 2026-12-26: names and app names "go in incorrectly"):
/// contact first names, the front app's visible control labels and the installed app names. They are data, used
/// only as recognition hints on this Mac; they never leave it and are never logged (counts only).
///
/// Each hint is one line of 1…40 characters, at most 4 words, no control characters; duplicates
/// (case-insensitive) are dropped. Names come first (at most `maxNames`), then labels (at most `maxLabels`),
/// then app names fill the rest up to `maxTotal`.
public struct SpeechHints: Sendable, Equatable {
    public static let maxTotal = 100
    public static let maxNames = 15
    public static let maxLabels = 35
    public static let maxLength = 40
    public static let maxWords = 4
    /// The assistant's own name (renamed 2026-12-25 from "Atlas"), always a hint first among the app names (on
    /// device) and the cloud keyterms, so "Housefly, …" is heard right. The old name needs no hint: it is a word.
    public static let assistantName = "Housefly"

    public var words: [String]
    public var counts: Counts

    /// Per source, after cleaning and capping: what the logs may say.
    public struct Counts: Sendable, Equatable {
        public var apps: Int
        public var names: Int
        public var labels: Int
        public var total: Int { apps + names + labels }

        public init(apps: Int, names: Int, labels: Int) {
            self.apps = apps
            self.names = names
            self.labels = labels
        }
    }

    public static let empty = SpeechHints(words: [], counts: Counts(apps: 0, names: 0, labels: 0))

    public init(words: [String], counts: Counts) {
        self.words = words
        self.counts = counts
    }

    public static func build(apps: [String], names: [String], labels: [String]) -> SpeechHints {
        var seen = Set<String>()
        var words: [String] = []
        func take(_ source: [String], cap: Int) -> Int {
            var taken = 0
            for raw in source {
                guard taken < cap, words.count < maxTotal else { break }
                guard let text = clean(raw), seen.insert(text.lowercased()).inserted else { continue }
                words.append(text)
                taken += 1
            }
            return taken
        }
        let n = take(names, cap: maxNames)
        let l = take(labels, cap: maxLabels)
        let a = take(apps, cap: maxTotal)
        return SpeechHints(words: words, counts: Counts(apps: a, names: n, labels: l))
    }

    /// One trimmed line, whitespace runs collapsed, or nil when it isn't a usable hint.
    static func clean(_ raw: String) -> String? {
        guard raw.unicodeScalars.allSatisfy({ ($0.value >= 0x20 && $0.value != 0x7F) || $0 == "\t" }) else {
            return nil
        }
        let parts = raw.split(whereSeparator: { $0 == " " || $0 == "\t" })
        guard (1...maxWords).contains(parts.count) else { return nil }
        let text = parts.joined(separator: " ")
        guard (1...maxLength).contains(text.count), text.contains(where: { $0.isLetter }) else { return nil }
        return text
    }
}
