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

    /// F094: `--no-endpoint` (release-only) and `--runs`, for the stt_tail comparison.
    @Test func endpointAndRunsParse() {
        #expect(
            SttCheckArgs.parse(["listen", "--seconds", "6"])
                == .listen(seconds: 6, fast: false, locale: nil, endpoint: true, runs: 1))
        #expect(
            SttCheckArgs.parse(["listen", "--seconds", "6", "--no-endpoint", "--runs", "3"])
                == .listen(seconds: 6, fast: false, locale: nil, endpoint: false, runs: 3))
        for args in [
            ["listen", "--seconds", "6", "--runs", "0"], ["listen", "--seconds", "6", "--runs", "6"],
            ["listen", "--seconds", "6", "--runs", "x"], ["listen", "--seconds", "6", "--runs"],
            ["probe", "--no-endpoint"], ["probe", "--runs", "2"],
        ] {
            #expect(SttCheckArgs.parse(args) == nil, "\(args)")
        }
    }

    /// Spec 7 note: stt_tail grouped by how the utterance ended, with the bias spelled out.
    @Test func sttTailSummaryIsSplitByEndpointed() {
        let runs: [(endpointed: Bool, sttTailMs: Int64?)] = [
            (true, 540), (false, 140), (true, 620), (false, nil),
        ]
        let bias = "(understated by up to one chunk plus input latency)"
        #expect(SttTailSummary.line(runs) == "stt_tail_ms endpointed: 540 620 | released: 140 - \(bias)")
        #expect(SttTailSummary.line([]) == "stt_tail_ms endpointed: - | released: - \(bias)")
    }
}
