import Foundation
import HCAudio
import Testing

/// F094: the pure trailing-pause detector (contract Decision 2 + Rev 2 items 1, 5 and the floor option).
extension HCAudioTests {
    typealias Decision = PauseDetector.Decision

    /// Runs levels through a fresh detector, each chunk `chunkMs` long.
    private static func run(
        _ levels: [Int?], chunkMs: Int64 = 100, config: EndpointConfig = .standard, hasText: Bool = true
    ) -> (PauseDetector, [Decision]) {
        var detector = PauseDetector(config: config)
        var decisions: [Decision] = []
        for level in levels {
            decisions.append(
                detector.observe(level: level, durationUs: chunkMs * 1000, hasText: hasText).decision)
        }
        return (detector, decisions)
    }

    private static func repeated(_ level: Int?, _ count: Int) -> [Int?] {
        Array(repeating: level, count: count)
    }

    @Test func standardThresholdsAreTheContractsNumbers() {
        let config = EndpointConfig.standard
        #expect(config.marginDb == 10)
        #expect(config.initialFloorDb == -60)
        #expect(config.floorRiseDbPerSecond == 1)
        #expect(config.floorRange == -90 ... -40)
        #expect(config.digitalSilenceDb == -100)
        #expect(config.minSpeech == .milliseconds(100))
        #expect(config.finalizeAfter == .milliseconds(300))
        #expect(config.endpointAfter == .milliseconds(500))
        #expect(ListenConfig.standard.endpointing == config)
    }

    /// speed (ADR 0069): tap to start commits after 600 ms of quiet, but a 500 ms breath mid-sentence (speech,
    /// pause, speech) never ends the utterance; it finalizes early once and the speech after it carries on.
    @Test func tapToStartSurvivesABreathAndCommitsAtSixHundred() {
        let speech = Self.repeated(-20, 5)
        let breath = Self.repeated(-70, 5)
        let (_, decisions) = Self.run(speech + breath + speech + Self.repeated(-70, 6), config: .tapToStart)
        let firstPause = decisions[5 ..< 10]
        #expect(!firstPause.contains(.endpoint))
        #expect(firstPause.contains(.finalize))
        #expect(decisions[15 ..< 20].allSatisfy { $0 != .endpoint })
        #expect(decisions.last == .endpoint)
    }

    @Test func chunksAreClassifiedAgainstTheFloorBeforeThem() {
        var detector = PauseDetector(config: .standard)
        #expect(detector.floorDb == -60)
        #expect(detector.observe(level: -50, durationUs: 100_000, hasText: true).isSpeech)
        #expect(!detector.observe(level: -51, durationUs: 100_000, hasText: true).isSpeech)
        #expect(detector.observe(level: nil, durationUs: 100_000, hasText: true).isSpeech)
        // A quieter chunk drops the floor at once.
        #expect(!detector.observe(level: -70, durationUs: 100_000, hasText: true).isSpeech)
        #expect(detector.floorDb == -70)
        #expect(detector.observe(level: -60, durationUs: 100_000, hasText: true).isSpeech)
    }

    @Test func theFloorRisesSlowlyAndOnlyOnQuietChunks() {
        // 3 s of −65 quiet after a −70 floor: +1 dB per second → −67.
        let (rising, _) = Self.run([-70] + Self.repeated(-65, 30))
        #expect(abs(rising.floorDb - -67) < 1e-9)
        // 25 s of continuous speech never moves it.
        let (speaking, _) = Self.run([-70] + Self.repeated(-20, 250))
        #expect(speaking.floorDb == -70)
        // Noise above the threshold from the start is speech forever: no pause, no endpoint.
        let (noisy, decisions) = Self.run(Self.repeated(-45, 50))
        #expect(noisy.floorDb == -60)
        #expect(decisions.allSatisfy { $0 == .none })
        #expect(noisy.speechUs == 5_000_000)
    }

    @Test func theFloorIsClamped() {
        let (low, _) = Self.run([-95])
        #expect(low.floorDb == -90)
        var config = EndpointConfig.standard
        config.initialFloorDb = -20
        #expect(PauseDetector(config: config).floorDb == -40)
    }

    /// Rev 2 item 1: digital silence counts as silence but never moves the floor.
    @Test func digitalSilenceNeverMovesTheFloor() {
        let levels: [Int?] = [-120] + Self.repeated(-60, 5) + Self.repeated(-20, 3) + Self.repeated(-60, 5)
        let (detector, decisions) = Self.run(levels)
        #expect(detector.floorDb == -60)
        #expect(decisions.suffix(5) == [.none, .none, .finalize, .none, .endpoint])
        // After speech, digital silence is still silence.
        let (_, zeros) = Self.run(Self.repeated(-20, 2) + Self.repeated(-120, 3))
        #expect(zeros.last == .finalize)
        let (_, sentinel) = Self.run(Self.repeated(-20, 2) + Self.repeated(-100, 3))
        #expect(sentinel.last == .finalize)
    }

    @Test func aTrailingPauseFinalizesOnceThenEndpoints() {
        let (detector, decisions) = Self.run(Self.repeated(-20, 2) + Self.repeated(-70, 6))
        #expect(decisions == [.none, .none, .none, .none, .finalize, .none, .endpoint, .endpoint])
        #expect(detector.speechUs == 200_000)
        #expect(detector.silenceUs == 600_000)
        #expect(detector.lastSpeechLevelKnown)
    }

    @Test func leadingSilenceAndTooLittleSpeechNeverCount() {
        let (_, leading) = Self.run(Self.repeated(-70, 20))
        #expect(leading.allSatisfy { $0 == .none })
        // 50 ms of speech is under minSpeech (100 ms).
        let (_, short) = Self.run([-20] + Self.repeated(-70, 12), chunkMs: 50)
        #expect(short.allSatisfy { $0 == .none })
        let (_, enough) = Self.run(Self.repeated(-20, 2) + Self.repeated(-70, 10), chunkMs: 50)
        #expect(
            enough.suffix(10) == [
                .none, .none, .none, .none, .none, .finalize, .none, .none, .none, .endpoint,
            ])
    }

    @Test func resumedSpeechResetsThePause() {
        let levels =
            Self.repeated(-20, 2) + Self.repeated(-70, 4) + Self.repeated(-20, 2) + Self.repeated(-70, 5)
        let (_, decisions) = Self.run(levels)
        #expect(
            decisions == [
                .none, .none, .none, .none, .finalize, .none, .none, .none, .none, .none, .finalize, .none,
                .endpoint,
            ])
    }

    @Test func unknownLevelsCountAsSpeech() {
        // An unknown chunk inside a pause restarts it: 200 ms + unknown + 200 ms never reaches 300 ms.
        let levels = Self.repeated(-20, 2) + Self.repeated(-70, 2) + [nil] + Self.repeated(-70, 2)
        let (detector, decisions) = Self.run(levels)
        #expect(decisions.allSatisfy { $0 == .none })
        #expect(!detector.lastSpeechLevelKnown)
        let (unknown, none) = Self.run(Self.repeated(nil, 50))
        #expect(none.allSatisfy { $0 == .none })
        #expect(unknown.speechUs == 5_000_000)
    }

    @Test func oneLongChunkAcrossBothThresholdsOnlyEndpoints() {
        let (_, decisions) = Self.run([-20, -70], chunkMs: 600)
        #expect(decisions == [.none, .endpoint])
    }

    @Test func noTextNeverEndpointsAndReleaseOnlyNeverEndpoints() {
        let levels = Self.repeated(-20, 2) + Self.repeated(-70, 8)
        let (_, noText) = Self.run(levels, hasText: false)
        #expect(noText.filter { $0 == .finalize }.count == 1)
        #expect(!noText.contains(.endpoint))
        var detector = PauseDetector(config: .standard)
        for level in levels { _ = detector.observe(level: level, durationUs: 100_000, hasText: false) }
        #expect(detector.observe(level: -70, durationUs: 100_000, hasText: true).decision == .endpoint)
        var config = EndpointConfig.standard
        config.endpointAfter = nil
        let (_, releaseOnly) = Self.run(levels, config: config)
        #expect(releaseOnly.filter { $0 == .finalize }.count == 1)
        #expect(!releaseOnly.contains(.endpoint))
    }

    /// Rev 2 item 5: invalid values clamp to the documented defaults; a bad endpoint is release-only.
    @Test func invalidConfigIsValidated() {
        func with(_ change: (inout EndpointConfig) -> Void) -> EndpointConfig {
            var config = EndpointConfig.standard
            change(&config)
            return config.validated()
        }
        #expect(EndpointConfig.standard.validated() == .standard)
        #expect(with { $0.finalizeAfter = .zero }.finalizeAfter == .milliseconds(300))
        #expect(with { $0.finalizeAfter = .milliseconds(-5) }.finalizeAfter == .milliseconds(300))
        #expect(with { $0.minSpeech = .zero }.minSpeech == .milliseconds(100))
        #expect(with { $0.marginDb = 0 }.marginDb == 10)
        #expect(with { $0.marginDb = -3 }.marginDb == 10)
        #expect(with { $0.endpointAfter = .zero }.endpointAfter == nil)
        #expect(with { $0.endpointAfter = .milliseconds(-1) }.endpointAfter == nil)
        #expect(with { $0.endpointAfter = .milliseconds(300) }.endpointAfter == nil)
        #expect(with { $0.endpointAfter = .milliseconds(200) }.endpointAfter == nil)
        #expect(with { $0.endpointAfter = .milliseconds(301) }.endpointAfter == .milliseconds(301))
        #expect(with { $0.endpointAfter = nil }.endpointAfter == nil)
    }
}
