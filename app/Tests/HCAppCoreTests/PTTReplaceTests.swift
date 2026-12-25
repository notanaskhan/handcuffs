import Testing

@testable import HCAppCore

/// F185 (contract § 0.5, Rev 2 R14): push-to-talk while a task runs. The press asks the same `SubmitRule`; on
/// `.replace` the mic opens with a fixed notice and nothing else is sent. Only a non-empty final replaces the task;
/// a bar close, an empty final or a refused mic leave it running.
@Suite struct PTTReplaceTests {
    typealias Rig = PTTModelTests.Rig
    static let first = PTTModelTests.first
    static let task = "tsk_0000000000000001"

    static func working() -> Rig {
        let rig = Rig()
        rig.bar.open()
        rig.bar.type("add bread")
        rig.bar.model.snapshot(BarRig.snap(.working(app: "Notes")))
        return rig
    }

    @Test func pressWhileWorkingOpensTheMicWithTheNotice() {
        let rig = Self.working()
        // A stale notice is cleared first, then the replace notice is set (mutant: set before the clear).
        rig.bar.model.notice = AppText.busyRetry
        rig.press()
        #expect(rig.listens == [.listen(id: Self.first, op: .start, app: "com.apple.Notes")])
        #expect(rig.bar.model.notice == AppText.replaceNotice)
        #expect(rig.ptt.indicator == .opening)
        #expect(rig.tasks.count == 1 && rig.bar.stops == 0)  // a press never cancels anything
        #expect(rig.bar.model.pending?.id == Self.task && rig.bar.model.replacing.isEmpty)
    }

    @Test func pressWithNothingRunningShowsNoReplaceNotice() {
        let rig = Rig()
        rig.press()
        #expect(rig.bar.model.notice == nil)
    }

    @Test func escapeWhileWorkingLeavesTheTaskAlone() {
        let rig = Self.working()
        rig.press()
        rig.bar.driver.perform(rig.bar.model.escape())
        rig.heard("click Increment", final: true)
        #expect(rig.listens.last == .listen(id: Self.first, op: .cancel, app: nil))
        #expect(rig.tasks.count == 1 && rig.bar.model.pending?.id == Self.task && rig.bar.stops == 0)
    }

    @Test func emptyFinalWhileWorkingSendsNothing() {
        let rig = Self.working()
        rig.press()
        rig.release()
        rig.heard("  \u{200B} ", final: true)
        #expect(rig.tasks.count == 1 && rig.bar.model.notice == AppText.replaceNotice)
        #expect(rig.bar.model.pending?.id == Self.task && rig.bar.model.replacing.isEmpty)
    }

    /// ADR 0068 amendment 2026-12-24: speech while a task runs joins it (a follow-up), name or not; nothing is
    /// replaced (a spoken "stop" stops; "instead …" goes in as a follow-up for the model).
    @Test func finalWhileWorkingJoinsTheTask() {
        let rig = Self.working()
        rig.press()
        rig.release()
        rig.heard("Housefly, click Increment", final: true)
        #expect(
            rig.sent == [
                .task(id: Self.task, text: "add bread", app: "com.apple.Notes"),
                .followUp(
                    id: "tsk_0000000000000002", text: "click Increment", app: "com.apple.Notes",
                    follows: Self.task),
            ])
        #expect(rig.bar.model.replacing.isEmpty && rig.bar.stops == 0)
    }

    @Test func aRefusedMicWhileWorkingLeavesTheTaskAlone() {
        let rig = Self.working()
        rig.press()
        rig.mic(.refused, Self.first, .busy)
        #expect(rig.tasks.count == 1 && rig.bar.model.pending?.id == Self.task)
    }
}
