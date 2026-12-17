import HCAudio
import Testing

@testable import hc_stt_check

/// The manual tool's arguments (Rev 2 optional: `--fast` with dictation is a usage error).
extension HCAudioTests {
    @Test func probeAndListenParse() {
        #expect(SttCheckArgs.parse(["probe"]) == .probe(locale: nil))
        #expect(SttCheckArgs.parse(["probe", "--locale", "en_GB"]) == .probe(locale: "en_GB"))
        #expect(
            SttCheckArgs.parse(["listen", "--seconds", "6"]) == .listen(seconds: 6, fast: false, locale: nil))
        #expect(
            SttCheckArgs.parse(["listen", "--fast", "--seconds", "15", "--locale", "en_US"])
                == .listen(seconds: 15, fast: true, locale: "en_US"))
    }

    @Test func badArgumentsAreUsageErrors() {
        for args in [
            [], ["listen"], ["listen", "--seconds", "0"], ["listen", "--seconds", "16"],
            ["listen", "--seconds", "x"], ["probe", "--fast"], ["probe", "--locale"], ["record"],
            ["listen", "--seconds", "5", "--out", "a.wav"], ["probe", "--locale", "en US"],
        ] {
            #expect(SttCheckArgs.parse(args) == nil, "\(args)")
        }
    }

    @Test func fastNeedsTheTranscriber() {
        #expect(SttCheckArgs.fastAllowed(fast: true, engine: .transcriber))
        #expect(!SttCheckArgs.fastAllowed(fast: true, engine: .dictation))
        #expect(SttCheckArgs.fastAllowed(fast: false, engine: .dictation))
        #expect(SttCheckArgs.fastUsage == "--fast needs the transcriber engine")
    }
}
