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

    /// No wake word, ever (ADR 0068 amendment 2026-12-24): while a task runs, everything said joins it; the
    /// name is optional and dropped; stopping works the same.
    @Test(arguments: [
        ("open notes", HandsFreeCommand.followUp("open notes")),
        ("play the next video now", .followUp("play the next video now")),
        ("no, Safari instead", .followUp("no, Safari instead")),
        ("instead search for dogs", .followUp("instead search for dogs")),
        ("Housefly, open notes", .followUp("open notes")),
        ("hey Housefly open notes", .followUp("open notes")),
        ("stop", .stop), ("Housefly stop", .stop), ("stop listening", .stopListening),
        ("uh", .ignore(words: 0)),
    ])
    func whileATaskRunsEverythingSaidIsAFollowUp(_ said: String, _ expected: HandsFreeCommand) {
        #expect(HandsFreeCommand.classify(said, taskRunning: true, name: "Housefly") == expected)
    }

    @Test func theNameIsNeverRequiredAndDroppedWhenSaid() {
        #expect(HandsFreeCommand.classify("Housefly, open notes") == .task("open notes"))
        #expect(HandsFreeCommand.classify("open notes") == .task("open notes"))
        #expect(
            HandsFreeCommand.classify("tell Housefly to wait", taskRunning: true)
                == .followUp("tell Housefly to wait"))
    }

    /// Renamed 2026-12-25 ("Atlas" is now "Housefly"): the old name is still dropped silently for a while, beside
    /// the current one and a name the user chose.
    @Test func theFormerNameAtlasIsStillDropped() {
        #expect(HandsFreeCommand.classify("Atlas, open notes") == .task("open notes"))
        #expect(
            HandsFreeCommand.classify("hey atlas open notes", taskRunning: true) == .followUp("open notes"))
        #expect(HandsFreeCommand.classify("Atlas stop", taskRunning: true) == .stop)
        #expect(HandsFreeCommand.classify("Nova, open notes", name: "Nova") == .task("open notes"))
        #expect(HandsFreeCommand.classify("Housefly, open notes", name: "Nova") == .task("open notes"))
    }

    @Test func aTaskIsTheCleanedText() {
        #expect(HandsFreeCommand.classify("  open\n\tnotes  ") == .task("open notes"))
    }
}
