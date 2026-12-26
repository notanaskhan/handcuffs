import Foundation
import Testing

@testable import HCAppCore

/// F180: the v1.1 brain → app messages against the shared fixtures (the brain's encoder writes the same bytes,
/// tests/unit/app/test_task_messages.py), and the task id rule.
@Suite struct AppChannelTaskTests {
    static func decode(_ name: String) throws -> AppChannelCodec.BrainMessage {
        try AppChannelCodec.decode(Data(try ModelTests.fixture(name).dropLast()))
    }

    @Test func progressFixturesDecode() throws {
        guard case .progress(let p) = try Self.decode("valid/progress_would_do.json") else {
            Issue.record()
            return
        }
        #expect(p.task == "tsk_A1b2C3d4E5f6G7h8" && p.agent == "agt_cli" && p.app == "com.apple.Notes")
        #expect(p.step == 1 && p.verb == .tap && p.kind == .wouldDo && p.label == "Add")
        guard case .progress(let hidden) = try Self.decode("valid/progress_label_null.json") else {
            Issue.record()
            return
        }
        #expect(hidden.label == nil && hidden.verb == .put)
        guard case .progress(let denied) = try Self.decode("valid/progress_denied.json") else {
            Issue.record()
            return
        }
        #expect(denied.kind == .denied)
    }

    @Test func fileAndIntegrationStepsDecodeAndRead() throws {  // 1.17 (fix-actions)
        guard case .progress(let file) = try Self.decode("valid/progress_file.json"),
            case .progress(let integration) = try Self.decode("valid/progress_integration.json")
        else {
            Issue.record()
            return
        }
        #expect(file.verb == .file && file.label == nil && integration.verb == .integration)
        #expect(StepText.line(file, app: "Finder") == "Working with files…")
        #expect(StepText.did(file, app: "Finder") == "Worked with files")
        #expect(TaskLines.progress(file) == "1. Doing: work with files")
    }

    @Test func labelsAreCountedInUnicodeScalars() throws {  // M36
        guard case .progress(let p) = try Self.decode("valid/progress_label_80_emoji.json") else {
            Issue.record()
            return
        }
        let label = try #require(p.label)
        #expect(label.unicodeScalars.count == 80)
        #expect(label.count == 60)  // graphemes: fewer
        #expect(label.utf16.count == 120)  // UTF-16: more
        #expect(throws: AppChannelCodec.Invalid.self) {
            try Self.decode("invalid/progress_label_81_combining.json")
        }
    }

    @Test func resultFixturesDecode() throws {
        let expected: [(String, AppChannelCodec.Outcome, AppChannelCodec.Reason?)] = [
            ("result_done", .done, nil), ("result_cancelled_confirm", .cancelled, .confirmUnavailable),
            ("result_stopped", .stopped, nil), ("result_failed_busy", .failed, .busy),
            ("result_failed_gave_up", .failed, .gaveUp),
            ("result_cancelled_needs_answer", .cancelled, .needsAnswer),
        ]
        for (name, outcome, reason) in expected {
            guard case .result(let r) = try Self.decode("valid/\(name).json") else {
                Issue.record("\(name)")
                continue
            }
            #expect(r.outcome == outcome && r.reason == reason && r.task == "tsk_A1b2C3d4E5f6G7h8")
        }
    }

    @Test func taskIDs() {
        #expect(AppChannelCodec.isTaskID("tsk_A1b2C3d4E5f6G7h8"))
        #expect(AppChannelCodec.isTaskID("tsk_" + String(repeating: "a", count: 32)))
        for bad in [
            "tsk_short", "tsk_" + String(repeating: "a", count: 33), "tsk_A1b2C3d4E5f6G7h\n",
            "TSK_A1b2C3d4E5f6G7h8",
            "tsk_A1b2C3d4E5f6G7h_", "tsk_A1b2C3d4E5f6G7hé",
        ] {
            #expect(!AppChannelCodec.isTaskID(bad), "\(bad)")
            #expect(throws: AppChannelCodec.Invalid.self) {
                try AppChannelCodec.encode(.task(id: bad, text: "hi", app: "com.apple.Notes"))
            }
        }
    }

    @Test func otherBadTaskLinesAreRefused() {
        for line in [
            #"{"v":1,"type":"progress","body":{"agent":"agt_cli","app":"com.apple.Notes","kind":"would_do","label":"x","step":1,"task":"tsk_A1b2C3d4E5f6G7h8","verb":"tap","live":true}}"#,
            #"{"v":1,"type":"progress","body":{"agent":"agt_cli","app":"com.apple.Notes","kind":"would_do","label":5,"step":1,"task":"tsk_A1b2C3d4E5f6G7h8","verb":"tap"}}"#,
            #"{"v":1,"type":"progress","body":{"agent":"agt_cli","app":"com.apple.Notes","kind":"would_do","label":null,"step":1000,"task":"tsk_A1b2C3d4E5f6G7h8","verb":"tap"}}"#,
            #"{"v":1,"type":"result","body":{"agent":"agt_cli","denied":0,"outcome":"done","planned":true,"reason":null,"task":"tsk_A1b2C3d4E5f6G7h8"}}"#,
            #"{"v":1,"type":"result","body":{"agent":"agt_cli","denied":0,"outcome":"done","planned":1,"reason":5,"task":"tsk_A1b2C3d4E5f6G7h8"}}"#,
        ] {
            #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(Data(line.utf8)) }
        }
    }
}
