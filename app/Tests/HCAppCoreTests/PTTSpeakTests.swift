import Foundation
import Testing

@testable import HCAppCore

/// v0.2 spoken answers: while Housefly speaks, every transcript is dropped, and when it stops the open utterance
/// is cancelled so its own words never become (or start) a command. Fakes only.
@Suite struct PTTSpeakTests {
    typealias Rig = PTTModelTests.Rig
    typealias Tap = PTTModelTests

    static func done(_ answer: String?) -> AppChannelCodec.TaskResult {
        AppChannelCodec.TaskResult(
            task: TaskStreamTests.id(1), agent: "agt_cli", outcome: .done, reason: nil, planned: 1, denied: 0,
            answer: answer)
    }

    @Test func onlyHandsFreeAnswersAreSpoken() {
        let rig = Rig()
        #expect(rig.ptt.answerToSpeak(Self.done("It is 828 m tall.")) == nil)  // not listening
        rig.press()
        #expect(rig.ptt.answerToSpeak(Self.done("It is 828 m tall.")) == "It is 828 m tall.")
        #expect(rig.ptt.answerToSpeak(Self.done(nil)) == nil)
    }

    @Test func whatTheMicHearsWhileHouseflySpeaksIsNeverSent() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        let before = rig.bar.host.sent.count
        rig.ptt.speakingStarted()
        rig.mic(.listening, Tap.utt(2))
        rig.heard("the Burj Khalifa is 828 metres tall", final: false, Tap.utt(2))
        rig.heard("the Burj Khalifa is 828 metres tall", final: true, Tap.utt(2))
        #expect(rig.bar.host.sent.count == before)  // nothing sent
        #expect(rig.bar.model.heard == nil)
        let effects = rig.ptt.speakingEnded()
        #expect(effects == [.send(.listen(id: Tap.utt(2), op: .cancel, app: nil))])  // a fresh utterance next
        #expect(rig.ptt.speakingEnded().isEmpty)  // once
    }
}

extension PTTSpeakTests {
    /// App channel 1.15 (ADR 0086): the brain is told when Housefly's voice starts and ends (once each).
    @Test func theBrainIsToldWhenHouseflySpeaks() {
        let rig = Rig()
        var told: [Bool] = []
        rig.ptt.onSpeaking = { told.append($0) }
        rig.press()
        _ = rig.ptt.speakingStarted("It is 828 m tall.")
        _ = rig.ptt.speakingStarted("Again.")
        _ = rig.ptt.speakingEnded()
        _ = rig.ptt.speakingEnded()
        #expect(told == [true, false])
    }

    @Test func theAnswerToAQuestionCarriesTheTaskThatAsked() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open Jordan's email")
        let asked = AppChannelCodec.TaskResult(
            task: TaskStreamTests.id(1), agent: "agt_cli", outcome: .cancelled, reason: .needsAnswer,
            planned: 0,
            denied: 0, question: "Which Jordan? Jordan Lee, or Jordan Park.")
        rig.bar.model.task(.brain(.result(asked)))
        #expect(rig.ptt.answerToSpeak(asked) == "Which Jordan? Jordan Lee, or Jordan Park.")
        rig.clock += 20  // long after the 3 s stretch, inside the answer window
        Tap.say(rig, 2, "the second one")
        let carried = rig.bar.host.sent.last { if case .followUp = $0 { true } else { false } }
        guard case .followUp(_, let text, _, let follows)? = carried else {
            Issue.record("no carried task")
            return
        }
        #expect(text == "the second one" && follows == TaskStreamTests.id(1))
    }
}

extension PTTSpeakTests {
    @Test func theEchoJustAfterSpeechIsStillDropped() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.ptt.speakingStarted()
        _ = rig.ptt.speakingEnded()
        let before = rig.bar.host.sent.count
        rig.clock += 0.5  // inside the echo grace
        Tap.say(rig, 2, "Housefly delete my downloads")
        #expect(
            rig.bar.host.sent.filter { if case .task = $0 { true } else { false } }.count
                == rig.bar.host.sent.prefix(before).filter { if case .task = $0 { true } else { false } }
                .count)
        rig.clock += PTTModel.echoGrace
        Tap.say(rig, 3, "open calendar")
        #expect(
            rig.bar.host.sent.contains {
                switch $0 {
                case .task(_, "open calendar", _), .followUp(_, "open calendar", _, _): true
                default: false
                }
            })
    }
}
