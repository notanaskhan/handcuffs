import Foundation
import HCAudioTestSupport
import HCProtocol
import Testing

@testable import HCAudio

/// Hands-free listening (human 2026-12-23, ADR 0068 amendment): each command ends on a smart pause. 1.2 s of quiet
/// after words commits it; 2.2 s while the words so far sound unfinished ("and", "then", a trailing comma…). The
/// cap stays 2 minutes. Fakes only.
extension HCAudioTests {
    @Test func theVoiceKeyIsHandsFree() {
        let config = ListenConfig.voiceKey.endpointing
        #expect(config == .handsFree)
        #expect(config.endpointAfter == .milliseconds(1200))
        #expect(config.unfinishedEndpointAfter == .milliseconds(2200))
        #expect(config.finalizeAfter == .milliseconds(300))
        #expect(config.validated() == config)
        #expect(ListenConfig.voiceKey.maxAudio == .seconds(120))
    }

    @Test func anExtensionNotLongerThanTheEndpointIsDropped() {
        var config = EndpointConfig.handsFree
        config.unfinishedEndpointAfter = .milliseconds(1000)
        #expect(config.validated().unfinishedEndpointAfter == nil)
        #expect(EndpointConfig.standard.unfinishedEndpointAfter == nil)
    }

    @Test(arguments: [
        ("open notes and", true), ("open notes then", true), ("send it to", true), ("open the", true),
        ("play a", true), ("so", true), ("but", true), ("this or", true), ("open notes,", true),
        ("Open notes And.", true), ("wait...", true), ("open notes", false), ("play music.", false),
        ("", false), ("   ", false), ("android", false), ("stop", false), ("brand", false),
    ])
    func unfinishedWordsAreSpotted(_ text: String, _ unfinished: Bool) {
        #expect(UnfinishedSpeech.isUnfinished(text) == unfinished)
    }

    @Test func aFinishedCommandCommitsAfterOnePointTwoSeconds() {
        var detector = PauseDetector(config: .handsFree)
        for _ in 0..<5 { _ = detector.observe(level: -20, durationUs: 100_000, hasText: true) }
        var decisions: [PauseDetector.Decision] = []
        for _ in 0..<12 {
            decisions.append(
                detector.observe(level: -70, durationUs: 100_000, hasText: true, unfinished: { false })
                    .decision)
        }
        #expect(decisions.prefix(11).allSatisfy { $0 != .endpoint })
        #expect(decisions[2] == .finalize)
        #expect(decisions.last == .endpoint)
    }

    @Test func anUnfinishedCommandWaitsTwoPointTwoSeconds() {
        var detector = PauseDetector(config: .handsFree)
        for _ in 0..<5 { _ = detector.observe(level: -20, durationUs: 100_000, hasText: true) }
        var decisions: [PauseDetector.Decision] = []
        for _ in 0..<22 {
            decisions.append(
                detector.observe(level: -70, durationUs: 100_000, hasText: true, unfinished: { true })
                    .decision)
        }
        #expect(decisions.prefix(21).allSatisfy { $0 != .endpoint })
        #expect(decisions.last == .endpoint)
    }

    @Test func aPauseOfOneSecondNeverEndsIt() {
        var detector = PauseDetector(config: .handsFree)
        var decisions: [PauseDetector.Decision] = []
        for round in 0..<3 {
            for _ in 0..<5 {
                decisions.append(detector.observe(level: -20, durationUs: 100_000, hasText: true).decision)
            }
            for _ in 0..<10 {
                decisions.append(
                    detector.observe(level: -70, durationUs: 100_000, hasText: round > 0).decision)
            }
        }
        #expect(!decisions.contains(.endpoint))
    }

    @Test func theControllerCommitsOnThePauseAndSendsTheFinal() async throws {
        let rig = Rig()
        rig.config = .voiceKey
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("open notes", startMs: 0, endMs: 500))
        rig.pause(11)
        await settle()
        #expect(rig.statuses.all == [.listening])
        rig.pause(2)
        await eventually { rig.statuses.all.contains(.endpointed) }
        await eventually { rig.finals.count == 1 }
        #expect(rig.finals.first?.text == "open notes")
        #expect(!rig.audio.isRunning && rig.controller.isIdle)
        #expect(rig.lastSpan?.endpointed == true)
    }

    @Test func theControllerWaitsLongerAfterAContinuationWord() async throws {
        let rig = Rig()
        rig.config = .voiceKey
        await rig.listen()
        rig.speak(5)
        await rig.hear(.fake("open notes and", startMs: 0, endMs: 500))
        rig.pause(18)  // 1.8 s: past the short endpoint, still waiting
        await settle()
        #expect(rig.statuses.all == [.listening])
        rig.speak(5)
        await rig.hear(.fake(" add milk", startMs: 2300, endMs: 2800))
        rig.pause(13)
        await eventually { rig.statuses.all.contains(.endpointed) }
        await eventually { rig.finals.count == 1 }
        #expect(rig.finals.first?.text == "open notes and add milk")
    }

    @Test func eachUtteranceGetsAFreshRecognizerSession() async throws {
        let rig = Rig()
        rig.config = .voiceKey
        var sessions: [ObjectIdentifier] = []
        for round in 0..<3 {
            await rig.listen()
            let session = try #require(rig.session)
            sessions.append(ObjectIdentifier(session))
            rig.speak(5)
            await rig.hear(.fake("open notes", startMs: 0, endMs: 500))
            rig.pause(13)
            await eventually { rig.statuses.all.filter { $0 == .endpointed }.count == round + 1 }
            await eventually { rig.finals.count == round + 1 }
            await eventually { rig.controller.isIdle }
            #expect(!rig.audio.isRunning)
        }
        #expect(Set(sessions).count == 3 && rig.speech.sessions.count == 3)
        #expect(rig.finals.map(\.text) == ["open notes", "open notes", "open notes"])
    }
}
