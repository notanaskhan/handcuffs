import Foundation

/// Which locale the on-device recognizer uses (human 2026-12-26): the user's first preferred language the
/// recognizer supports (e.g. en-GB or en-IN rather than the en-US default), then the configured locale, then
/// en-US. A preferred language without a region takes the system region ("en" + region IN → en-IN).
public enum SpeechLocale {
    /// Where the chosen locale came from. Closed values, safe for logs.
    public enum Source: String, Sendable, Equatable {
        case preferredFirst = "preferred_first"
        case preferredOther = "preferred_other"
        case configured
        case fallbackEnUS = "fallback_en_us"
    }

    public struct Candidate: Sendable, Equatable {
        public var locale: Locale
        public var source: Source
    }

    public static let fallback = Locale(identifier: "en_US")

    /// In order of preference, without repeats (by identifier).
    public static func candidates(preferred: [String], configured: Locale, region: String?) -> [Candidate] {
        var out: [Candidate] = []
        var seen = Set<String>()
        func add(_ locale: Locale, _ source: Source) {
            let key = locale.identifier(.bcp47).lowercased()
            guard !key.isEmpty, seen.insert(key).inserted else { return }
            out.append(Candidate(locale: locale, source: source))
        }
        for (index, raw) in preferred.prefix(8).enumerated() {
            var locale = Locale(identifier: raw)
            if locale.region == nil, let region, !region.isEmpty {
                locale = Locale(identifier: locale.identifier(.bcp47) + "-" + region)
            }
            add(locale, index == 0 ? .preferredFirst : .preferredOther)
        }
        add(configured, .configured)
        add(fallback, .fallbackEnUS)
        return out
    }

    /// What one engine uses: the first candidate whose model is installed, else the first one supported (so a
    /// consented download fetches the preferred model). `supported` maps a candidate to the engine's locale;
    /// `assets` reads that locale's model state. Nil when no candidate is supported.
    public struct Pick: Sendable, Equatable {
        public var locale: Locale
        public var source: Source
        public var assets: AssetState
    }

    public static func pick(
        _ candidates: [Candidate], supported: (Locale) async -> Locale?, assets: (Locale) async -> AssetState
    ) async -> Pick? {
        var first: Pick?
        var tried = Set<String>()
        for candidate in candidates {
            guard let locale = await supported(candidate.locale),
                tried.insert(locale.identifier(.bcp47).lowercased()).inserted
            else { continue }
            let state = await assets(locale)
            let found = Pick(locale: locale, source: candidate.source, assets: state)
            if state == .installed { return found }
            if first == nil { first = found }
        }
        return first
    }

    /// Whether the chosen locale's region is the user's region (en-US on a UK Mac is false). Closed value.
    public static func regionMatches(_ locale: Locale?, region: String?) -> Bool {
        guard let chosen = locale?.region?.identifier, let region else { return false }
        return chosen.caseInsensitiveCompare(region) == .orderedSame
    }

    /// A locale id for logs: only letters, digits, `-` and `_`, at most 16 characters; anything else "other".
    public static func logID(_ locale: Locale?) -> String {
        guard let id = locale?.identifier(.bcp47), !id.isEmpty, id.count <= 16,
            id.unicodeScalars.allSatisfy({ CharacterSet.alphanumerics.contains($0) || $0 == "-" || $0 == "_" }
            ),
            id.allSatisfy(\.isASCII)
        else { return locale == nil ? "none" : "other" }
        return id
    }
}
