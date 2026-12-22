import Foundation
import Testing

@testable import HCAppCore

/// App channel 1.7: `result.question`, the planner's ask text, only with `cancelled` + `needs_answer`; the bar
/// shows it inside a fixed template, sanitised.
@Suite struct ResultQuestionTests {
    static let body =
        #""agent":"agt_cli","denied":0,"outcome":"cancelled","planned":1,"reason":"needs_answer","task":"tsk_A1b2C3d4E5f6G7h8""#

    static func line(_ extra: String, body: String = body) -> Data {
        Data(#"{"v":1,"type":"result","body":{\#(body)\#(extra)}}"#.utf8)
    }

    static func result(_ line: Data) throws -> AppChannelCodec.TaskResult? {
        guard case .result(let r) = try AppChannelCodec.decode(line) else { return nil }
        return r
    }

    @Test func theQuestionFixtureDecodes() throws {
        guard
            case .result(let result) = try AppChannelTaskTests.decode(
                "valid/result_needs_answer_question.json")
        else {
            Issue.record("not a result")
            return
        }
        #expect(result.outcome == .cancelled)
        #expect(result.reason == .needsAnswer)
        #expect(result.question == "Which Sam: Sam Lee or Sam Ortiz?")
    }

    @Test func noQuestionKeyMeansNoQuestion() throws {
        let r = try #require(try Self.result(Self.line("")))
        #expect(r.question == nil)
        let plain = try AppChannelTaskTests.decode("valid/result_cancelled_needs_answer.json")
        guard case .result(let old) = plain else {
            Issue.record("not a result")
            return
        }
        #expect(old.question == nil)
    }

    @Test(arguments: [
        "question_wrong_reason", "question_too_long", "question_control", "question_empty",
        "question_null",
    ])
    func theQuestionFixturesAreRefused(_ name: String) {
        #expect(throws: AppChannelCodec.Invalid.self) {
            try AppChannelTaskTests.decode("invalid/result_\(name).json")
        }
    }

    @Test func twoHundredScalarsFitAndOneMoreDoesNot() throws {
        let fits = String(repeating: "\u{1F600}", count: 200)
        #expect(try Self.result(Self.line(#","question":"\#(fits)""#))?.question == fits)
        #expect(throws: AppChannelCodec.Invalid.self) {
            try Self.result(Self.line(#","question":"\#(fits)a""#))
        }
    }

    @Test(arguments: [
        #"\u0007"#, #"\n"#, #"​"#, #"‮"#, #"⁦"#, #"﻿"#, #"\u0085"#, #"­"#, #" "#,
    ])
    func hiddenOrControlCharactersAreRefused(_ escaped: String) {
        #expect(throws: AppChannelCodec.Invalid.self) {
            try Self.result(Self.line(#","question":"Which\#(escaped)one?""#))
        }
    }

    @Test func aQuestionWithAnyOtherOutcomeOrReasonIsRefused() {
        let others = [
            #""agent":"agt_cli","denied":0,"outcome":"cancelled","planned":1,"reason":"declined","task":"tsk_A1b2C3d4E5f6G7h8""#,
            #""agent":"agt_cli","denied":0,"outcome":"cancelled","planned":1,"reason":null,"task":"tsk_A1b2C3d4E5f6G7h8""#,
            #""agent":"agt_cli","denied":0,"outcome":"failed","planned":1,"reason":"needs_answer","task":"tsk_A1b2C3d4E5f6G7h8""#,
            #""agent":"agt_cli","denied":0,"outcome":"done","planned":1,"reason":null,"task":"tsk_A1b2C3d4E5f6G7h8""#,
        ]
        for body in others {
            #expect(throws: AppChannelCodec.Invalid.self) {
                try Self.result(Self.line(#","question":"Which one?""#, body: body))
            }
        }
        #expect(throws: AppChannelCodec.Invalid.self) { try Self.result(Self.line(#","question":5"#)) }
        #expect(throws: AppChannelCodec.Invalid.self) {
            try Self.result(Self.line(#","question":"a","question":"b""#))
        }
    }

    // --- the bar's line ---------------------------------------------------------------------------------

    static func asked(_ question: String?) -> AppChannelCodec.TaskResult {
        AppChannelCodec.TaskResult(
            task: "t", agent: "agt_cli", outcome: .cancelled, reason: .needsAnswer, planned: 1, denied: 0,
            question: question)
    }

    @Test func theQuestionIsShownWithTheAgentsName() {
        #expect(
            TaskLines.result(Self.asked("Which Sam: Sam Lee or Sam Ortiz?"), mode: .rehearsal, agent: "Ada")
                == "Ada asks: “Which Sam: Sam Lee or Sam Ortiz?” — type your answer as a new task.")
    }

    @Test func withoutAName() {
        #expect(
            TaskLines.result(Self.asked("Which one?"), mode: .live)
                == "The agent asks: “Which one?” — type your answer as a new task.")
    }

    @Test func withoutAQuestionTheOldLineStays() {
        #expect(TaskLines.result(Self.asked(nil), mode: .rehearsal, agent: "Ada") == AppText.cancelledAnswer)
    }

    @Test func theQuestionAndNameAreSanitisedAndTheWholeQuestionShows() {
        let long = String(repeating: "q", count: 150)
        let line = TaskLines.result(
            Self.asked("Pick\u{202E} one\n\nnow \(long)"), mode: .rehearsal, agent: "A\u{0007}da")
        #expect(line == "Ada asks: “Pick one now \(long)” — type your answer as a new task.")
    }

    /// The bar names the agent from the session snapshot.
    @Test func theBarShowsTheQuestionWithTheSessionsAgentName() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("message Sam")
        let asked = AppChannelCodec.TaskResult(
            task: "tsk_0000000000000001", agent: "agt_cli", outcome: .cancelled, reason: .needsAnswer,
            planned: 0, denied: 0, question: "Which Sam?")
        rig.model.task(.brain(.result(asked)))
        #expect(rig.model.lines.last == "cli asks: “Which Sam?” — type your answer as a new task.")
    }

    /// A planner failure reads as a plain sentence, not jargon.
    @Test func aPlannerFailureSaysWhatHappenedInPlainWords() {
        let failed = AppChannelCodec.TaskResult(
            task: "t", agent: "agt_cli", outcome: .failed, reason: .plannerFailed, planned: 0, denied: 0)
        #expect(
            TaskLines.result(failed, mode: .rehearsal)
                == "Could not do it: the AI model's reply was cut off or couldn't be read — try again")
    }
}
