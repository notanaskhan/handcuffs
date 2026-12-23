import Foundation
import Testing

@testable import HCAppCore

/// Task stream (human 2026-12-24; app channel 1.12): speech from the same listening stretch continues the running
/// task as a follow-up (`task` with `follows`), with no name and no replace; a new request after a silence of
/// `continueGap` or more still needs the name. Fake clocks only.
@Suite struct TaskStreamTests {
    typealias Rig = PTTModelTests.Rig
    typealias Tap = PTTModelTests
    static func id(_ n: Int) -> String {
        let digits = String(n)
        return "tsk_" + String(repeating: "0", count: 16 - digits.count) + digits
    }
    static func follow(_ n: Int, _ text: String, follows: Int) -> AppChannelCodec.AppMessage {
        .followUp(id: id(n), text: text, app: "com.apple.Notes", follows: id(follows))
    }
    static func sent(_ rig: Rig) -> [AppChannelCodec.AppMessage] {
        rig.bar.host.sent.filter {
            switch $0 {
            case .task, .followUp: true
            default: false
            }
        }
    }

    // --- classify -----------------------------------------------------------------------------------------------

    @Test(arguments: [
        ("and then search for cats", HandsFreeCommand.continueTask("and then search for cats")),
        ("no, Safari instead", .continueTask("no, Safari instead")),
        ("Atlas, open notes", .task("open notes")),  // the name: a new request, it replaces
        ("stop", .stop), ("uh", .ignore(words: 0)), ("Spotify", .ignore(words: 1)),
    ])
    func whileATaskRunsTheSameStretchContinuesIt(_ said: String, _ expected: HandsFreeCommand) {
        #expect(HandsFreeCommand.classify(said, taskRunning: true, continuing: true) == expected)
    }

    @Test func continuingWithNothingRunningIsAPlainTask() {
        #expect(HandsFreeCommand.classify("search for cats", continuing: true) == .task("search for cats"))
        #expect(HandsFreeCommand.classify("search for cats", taskRunning: true) == .needsName)
    }

    // --- the recency window -------------------------------------------------------------------------------------

    @Test func speechRightAfterTheAutoSendJoinsTheRunningTask() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.clock += 1.5  // kept talking
        Tap.say(rig, 2, "and make a new note")
        let expected = [Tap.task(1, "open notes"), Self.follow(2, "and make a new note", follows: 1)]
        #expect(Self.sent(rig) == expected)
        #expect(rig.bar.model.pending?.id == Self.id(1) && rig.bar.model.following == [Self.id(2)])
        #expect(rig.bar.model.replacing.isEmpty && rig.bar.stops == 0)  // nothing replaced or stopped
        rig.clock += 2  // each follow-up keeps the stretch going
        Tap.say(rig, 3, "no, call it groceries")
        #expect(Self.sent(rig).last == Self.follow(3, "no, call it groceries", follows: 1))
    }

    @Test func aNewRequestAfterTheGapStillNeedsTheName() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.clock += PTTModel.continueGap
        Tap.say(rig, 2, "and make a new note")
        #expect(Self.sent(rig).count == 1)
        #expect(rig.bar.model.voiceHint?.text == AppText.sayNameFirst(AgentName.current))
    }

    @Test func theGapIsMeasuredToTheFirstWordsNotTheFinal() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.clock += 1
        rig.mic(.listening, Tap.utt(2))
        rig.heard("and make", final: false, Tap.utt(2))  // started within the gap
        rig.clock += 10  // a long sentence
        rig.heard("and make a new note", final: true, Tap.utt(2))
        #expect(Self.sent(rig).last == Self.follow(2, "and make a new note", follows: 1))
    }

    @Test func aNewPressStartsANewStretch() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.clock += 0.5
        rig.press()  // listening off
        rig.clock += 0.5
        rig.press()  // on again
        Tap.say(rig, 2, "and make a new note")
        #expect(Self.sent(rig).count == 1)
    }

    // --- results ------------------------------------------------------------------------------------------------

    @Test func aFollowUpsResultFinishesItsRowAndThePendingTaskStays() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.clock += 1
        Tap.say(rig, 2, "and make a new note")
        rig.bar.model.task(result(Self.id(2), .done))
        #expect(rig.bar.model.pending?.id == Self.id(1) && rig.bar.model.following.isEmpty)
        #expect(rig.bar.model.lines.isEmpty)  // one line, the task's own
        rig.bar.model.task(result(Self.id(1), .done))
        #expect(rig.bar.model.pending == nil && rig.bar.model.lastEnded == Self.id(1))
        #expect(rig.bar.model.lines.count == 1)
    }

    @Test func whenTheTaskEndedFirstTheFollowUpBecomesPending() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.clock += 1
        Tap.say(rig, 2, "and make a new note")
        rig.bar.model.task(result(Self.id(1), .done))  // the brain started the follow-up as a new task
        #expect(rig.bar.model.pending?.id == Self.id(2) && rig.bar.model.following.isEmpty)
    }

    @Test func speechJustAfterTheEndCarriesTheEndedTask() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.bar.model.task(result(Self.id(1), .done))
        rig.clock += 1
        Tap.say(rig, 2, "and make a new note")
        #expect(Self.sent(rig).last == Self.follow(2, "and make a new note", follows: 1))
        #expect(rig.bar.model.pending?.id == Self.id(2))
    }

    @Test func aRefusedFollowUpTakesBackOnlyItself() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.clock += 1
        rig.bar.host.accept = false
        Tap.say(rig, 2, "and make a new note")
        #expect(rig.bar.model.pending?.id == Self.id(1) && rig.bar.model.following.isEmpty)
    }

    // --- the codec ----------------------------------------------------------------------------------------------

    @Test func aFollowUpEncodesToTheFixtureBytes() throws {
        let line = try AppChannelCodec.encode(
            .followUp(
                id: "tsk_Z9y8X7w6V5u4T3s2", text: "then search for cats", app: "com.apple.Safari",
                follows: "tsk_A1b2C3d4E5f6G7h8"))
        #expect(line == (try ModelTests.fixture("valid/task_follows.json")))
    }

    @Test(arguments: ["task-1", "tsk_Z9y8X7w6V5u4T3s2"])
    func aBadFollowsIsNeverEncoded(_ follows: String) {
        #expect(throws: AppChannelCodec.Invalid.self) {
            try AppChannelCodec.encode(
                .followUp(id: "tsk_Z9y8X7w6V5u4T3s2", text: "x", app: "com.apple.Safari", follows: follows))
        }
    }
}
