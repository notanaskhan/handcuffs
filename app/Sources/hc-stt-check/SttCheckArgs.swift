import HCAudio

/// The manual check's command line (pure, tested through HCAudioTests).
enum SttCheckCommand: Equatable {
    case probe(locale: String?)
    case listen(seconds: Int, fast: Bool, locale: String?, endpoint: Bool = true, runs: Int = 1)
}

enum SttCheckArgs {
    static let usage =
        "usage: hc-stt-check probe [--locale ID] | "
        + "listen --seconds 1-15 [--fast] [--no-endpoint] [--runs 1-5] [--locale ID]"
    static let fastUsage = "--fast needs the transcriber engine"

    /// nil for anything else (exit 2). Locale ids are letters, digits, `_` and `-` only.
    static func parse(_ args: [String]) -> SttCheckCommand? {
        guard let verb = args.first else { return nil }
        var seconds: Int?
        var fast = false
        var endpoint = true
        var runs = 1
        var locale: String?
        var rest = args.dropFirst()[...]
        while let flag = rest.popFirst() {
            switch flag {
            case "--fast" where verb == "listen": fast = true
            case "--no-endpoint" where verb == "listen": endpoint = false
            case "--runs" where verb == "listen":
                guard let value = rest.popFirst().flatMap({ Int($0) }), (1...5).contains(value) else {
                    return nil
                }
                runs = value
            case "--seconds" where verb == "listen":
                guard let value = rest.popFirst().flatMap({ Int($0) }), (1...15).contains(value) else {
                    return nil
                }
                seconds = value
            case "--locale":
                guard let value = rest.popFirst(), isLocaleID(value) else { return nil }
                locale = value
            default: return nil
            }
        }
        switch verb {
        case "probe": return .probe(locale: locale)
        case "listen":
            return seconds.map {
                .listen(seconds: $0, fast: fast, locale: locale, endpoint: endpoint, runs: runs)
            }
        default: return nil
        }
    }

    /// `--fast` only exists on the transcriber engine.
    static func fastAllowed(fast: Bool, engine: SpeechEngine.Kind) -> Bool {
        !fast || engine == .transcriber
    }

    static func isLocaleID(_ text: String) -> Bool {
        (1...32).contains(text.count)
            && text.unicodeScalars.allSatisfy {
                ("a"..."z").contains($0) || ("A"..."Z").contains($0) || ("0"..."9").contains($0) || $0 == "_"
                    || $0 == "-"
            }
    }
}
