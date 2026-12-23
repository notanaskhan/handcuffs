import Foundation
import Testing

@testable import HCAppCore

/// v0.2 spoken answers: while Atlas speaks, every transcript is dropped, and when it stops the open utterance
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

    @Test func whatTheMicHearsWhileAtlasSpeaksIsNeverSent() {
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
