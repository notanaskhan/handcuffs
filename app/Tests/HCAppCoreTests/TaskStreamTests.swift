import Foundation
import Testing

@testable import HCAppCore

/// Task stream (human 2026-12-24; app channel 1.12; ADR 0068 amendment 2026-12-24): any speech while a task runs
/// continues it as a follow-up (`task` with `follows`), with no name and no replace; after it ends the next
/// request carries it (the brain's carry window decides). Fake clocks only.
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

    // --- any speech while a task runs (ADR 0068 amendment 2026-12-24: no 3 s gap, no name) -------------------

    @Test func speechWhileATaskRunsJoinsItHoweverLongAfter() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.clock += 1.5
        Tap.say(rig, 2, "and make a new note")
        rig.clock += 45  // long after the last final: still the running task's
        Tap.say(rig, 3, "no, call it groceries")
        let expected = [
            Tap.task(1, "open notes"), Self.follow(2, "and make a new note", follows: 1),
            Self.follow(3, "no, call it groceries", follows: 1),
        ]
        #expect(Self.sent(rig) == expected)
        #expect(
            rig.bar.model.pending?.id == Self.id(1) && rig.bar.model.following == [Self.id(2), Self.id(3)])
        #expect(rig.bar.model.replacing.isEmpty && rig.bar.stops == 0)  // nothing replaced or stopped
    }

    @Test func aNewPressStillJoinsTheRunningTask() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.clock += 0.5
        rig.press()  // listening off
        rig.clock += 0.5
        rig.press()  // on again
        Tap.say(rig, 2, "and make a new note")
        #expect(Self.sent(rig).last == Self.follow(2, "and make a new note", follows: 1))
    }

    @Test func theSeamCanDropSpeechNotMeantForHousefly() {
        let rig = Rig()
        rig.ptt.addressedToHousefly = { text, _ in !text.contains("weather") }
        rig.press()
        Tap.say(rig, 1, "open notes")
        Tap.say(rig, 2, "the weather tomorrow is sunny")
        #expect(Self.sent(rig) == [Tap.task(1, "open notes")] && rig.ptt.handsFree)
        #expect(rig.bar.model.voiceHint == nil)  // silently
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

    @Test func speechLongAfterTheEndStillNamesTheEndedTaskTheBrainDecides() {
        let rig = Rig()
        rig.press()
        Tap.say(rig, 1, "open notes")
        rig.bar.model.task(result(Self.id(1), .done))
        rig.clock += 600
        Tap.say(rig, 2, "open calendar")
        #expect(Self.sent(rig).last == Self.follow(2, "open calendar", follows: 1))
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
