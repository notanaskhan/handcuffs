import Testing

@testable import HCAppCore

/// Hands-free (ADR 0068 amendment 2026-12-23): what a final transcript is. Whole-utterance matches only, on the
/// cleaned text; filler never counts as words.
struct HandsFreeCommandTests {
    @Test(arguments: [
        ("stop", HandsFreeCommand.stop), ("Stop.", .stop), ("CANCEL!", .stop), ("uh, stop", .stop),
        ("stop listening", .stopListening), ("Stop listening, please.", .stopListening),
        ("open notes", .task("open notes")), ("stop the music", .task("stop the music")),
        ("cancel my meeting", .task("cancel my meeting")), ("", .ignore(words: 0)),
        ("um uh", .ignore(words: 0)),
        ("Spotify", .ignore(words: 1)), ("\u{202E}stop\u{200B}", .stop),
        ("open\u{0000} notes\u{202A}", .task("open notes")),
    ])
    func classifies(_ said: String, _ expected: HandsFreeCommand) {
        #expect(HandsFreeCommand.classify(said) == expected)
    }

    /// Decision (c), 2026-12-23: while a task runs, only "Atlas, …" gives a new task; stopping never needs the name.
    @Test(arguments: [
        ("open notes", HandsFreeCommand.needsName), ("play the next video now", .needsName),
        ("Atlas, open notes", .task("open notes")), ("hey Atlas open notes", .task("open notes")),
        ("ok atlas: open notes", .task("open notes")), ("stop", .stop), ("Atlas stop", .stop),
        ("stop listening", .stopListening), ("uh", .ignore(words: 0)),
    ])
    func whileATaskRunsANewTaskNeedsTheName(_ said: String, _ expected: HandsFreeCommand) {
        #expect(HandsFreeCommand.classify(said, taskRunning: true, name: "Atlas") == expected)
    }

    @Test func withNothingRunningTheNameIsOptionalAndDropped() {
        #expect(HandsFreeCommand.classify("Atlas, open notes") == .task("open notes"))
        #expect(HandsFreeCommand.classify("open notes") == .task("open notes"))
        #expect(HandsFreeCommand.classify("tell Atlas to wait", taskRunning: true) == .needsName)
    }

    @Test func aTaskIsTheCleanedText() {
        #expect(HandsFreeCommand.classify("  open\n\tnotes  ") == .task("open notes"))
    }
}
