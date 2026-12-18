import Foundation
import Testing

@testable import HCAppCore

/// F185 (contract § 0.5/§ 0.6/§ 3.2, Rev 2 R7): a new task replaces the running one. One `SubmitRule` decision
/// for typed and voice; nothing that isn't sent cancels anything; the replaced task's result line is shown once and
/// its history row finished.
@Suite struct SubmitRuleReplaceTests {
    static let pending = SubmitRule.Pending(id: "tsk_0000000000000001")
    static let worked = SubmitRule.Pending(id: "tsk_0000000000000001", sawWork: true)

    @Test func readyAndWorkingSendWithoutAPendingTask() {
        #expect(SubmitRule.decide(phase: .ready, pending: nil) == .send)
        #expect(SubmitRule.decide(phase: .working(app: "Notes"), pending: nil) == .send)
    }

    @Test(arguments: [pending, worked])
    func readyAndWorkingReplaceAPendingTask(_ pending: SubmitRule.Pending) {
        #expect(SubmitRule.decide(phase: .ready, pending: pending) == .replace)
        #expect(SubmitRule.decide(phase: .working(app: "Notes"), pending: pending) == .replace)
    }

    @Test(arguments: [
        (SessionHost.Phase.starting, AppText.starting), (.stopping, AppText.stopping),
        (.failed(.noBrain), AppText.brainNotRunning), (.otherSession, AppText.otherSession),
        (.quitting, AppText.quitting),
    ])
    func otherPhasesRefuseWithTheirLine(_ phase: SessionHost.Phase, _ line: String) {
        #expect(SubmitRule.decide(phase: phase, pending: nil) == .refuse(line))
        #expect(SubmitRule.decide(phase: phase, pending: Self.pending) == .refuse(line))
        #expect(SubmitRule.decide(phase: phase, pending: Self.worked) == .refuse(line))
    }
}

@Suite struct TaskReplaceBarTests {
    static let first = "tsk_0000000000000001"
    static let second = "tsk_0000000000000002"
    static let third = "tsk_0000000000000003"

    static func working() -> BarRig {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("add bread")
        rig.model.snapshot(BarRig.snap(.working(app: "Notes")))
        return rig
    }

    var tasks: (BarRig) -> [AppChannelCodec.AppMessage] {
        { rig in rig.host.sent.filter { if case .task = $0 { true } else { false } } }
    }

    @Test func aSecondTaskWhileWorkingIsSentAndReplaces() {
        let rig = Self.working()
        rig.type("add milk")
        #expect(
            rig.host.sent == [
                .task(id: Self.first, text: "add bread", app: Apps.notes.bundleID),
                .task(id: Self.second, text: "add milk", app: Apps.notes.bundleID),
            ])
        #expect(rig.model.pending?.id == Self.second && rig.model.replacing == [Self.first])
        #expect(rig.model.field.isEmpty && rig.model.notice == nil)
    }

    @Test(arguments: ["", "   ", "\n\t", "\u{202E}\u{200F}"])
    func emptyWhileWorkingSendsNothingAndKeepsThePending(_ text: String) {
        let rig = Self.working()
        rig.type(text)
        #expect(
            rig.host.sent.count == 1 && rig.model.pending?.id == Self.first && rig.model.replacing.isEmpty)
    }

    @Test func refusalsWhileWorkingSendNothing() {  // I7: too long, target gone
        let rig = Self.working()
        rig.type(String(repeating: "x", count: 2001))
        #expect(rig.model.notice == AppText.tooLong)
        rig.workspace.dead = [Apps.notes.pid]
        rig.type("add milk")
        #expect(rig.model.notice == AppText.targetGone)
        #expect(rig.host.sent.count == 1 && rig.model.pending?.id == Self.first)
    }

    @Test func doubleSubmitStillSendsOne() {  // F180 M7 kept: the second Enter finds the field empty
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("one")
        rig.driver.handle(.submit)
        rig.driver.handle(.submit)
        #expect(rig.host.sent.count == 1 && rig.model.replacing.isEmpty)
    }

    @Test func replaceTitleAndReason() {
        let idle = BarRig()
        idle.ready()
        idle.open()
        #expect(idle.view.submitTitle == AppText.submit && idle.view.reason == nil && idle.view.submitEnabled)
        let rig = Self.working()
        #expect(rig.view.submitTitle == AppText.stopAndSend && rig.view.reason == AppText.replaceHint)
        #expect(rig.view.submitEnabled)
        let noTarget = Self.working()
        noTarget.model.chooseTarget(99)
        #expect(!noTarget.view.submitEnabled && noTarget.view.reason == AppText.noTarget)
    }

    @Test func replacementShowsAStoppedLineThenBsLines() {
        let rig = Self.working()
        rig.model.task(progress(Self.first, step: 1))
        rig.type("add milk")
        #expect(rig.model.lines.isEmpty)
        rig.model.task(progress(Self.first, step: 2))  // a late line of the replaced task: not shown
        rig.model.task(result(Self.first, .stopped, .replaced))
        rig.model.task(progress(Self.second, step: 1))
        rig.model.task(result(Self.second, .done))
        #expect(
            rig.model.lines == [
                AppText.replacedResult, "1. Would click \"Add\"", AppText.planned(1),
            ])
        rig.model.task(result(Self.first, .stopped, .replaced))  // once
        #expect(rig.model.lines.count == 3)
        #expect(rig.model.history.entries.map(\.outcome) == [.done, .stopped])
        #expect(rig.model.replacing.isEmpty && rig.model.pending == nil)
    }

    @Test func threeQuickSubmitsFinishEveryHistoryRow() {  // Rev 2 R7, mutant 34
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("one")
        rig.type("two")
        rig.type("three")
        #expect(tasks(rig).count == 3 && rig.model.replacing == [Self.first, Self.second])
        rig.model.task(result(Self.first, .stopped, .replaced))
        rig.model.task(result(Self.second, .stopped, .replaced))
        rig.model.task(result(Self.third, .done))
        #expect(rig.model.history.entries.map(\.outcome) == [.done, .stopped, .stopped])
        #expect(rig.model.lines == [AppText.replacedResult, AppText.replacedResult, AppText.planned(1)])
    }

    @Test func replacingIsBounded() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        for n in 1...14 { rig.type("task \(n)") }
        #expect(rig.model.replacing.count == TaskHistory.capacity)
    }

    @Test func treeEndedFinishesEveryReplacedRow() {
        let rig = Self.working()
        rig.type("add milk")
        rig.model.task(.treeEnded(.stopped, stopIssued: true))
        #expect(rig.model.history.entries.map(\.outcome) == [.stopped, .stopped])
        #expect(rig.model.replacing.isEmpty && rig.model.pending == nil)
    }

    @Test func aRefusedReplacementKeepsTheRunningTask() {
        let rig = Self.working()
        rig.host.accept = false
        rig.type("add milk")
        #expect(rig.model.notice == AppText.busyRetry)
        #expect(rig.model.pending?.id == Self.first && rig.model.replacing.isEmpty)
    }

    @Test func theReplacedLineAndItsTemplate() {
        #expect(AppText.replacedResult == "Stopped: replaced by your new task.")
        #expect(AppText.stopAndSend == "Stop and send")
        #expect(AppText.replaceHint == "Sending a new task stops this one.")
        #expect(AppText.replaceNotice == "Your new task will replace the current one.")
        let line = TaskLines.result(
            AppChannelCodec.TaskResult(
                task: Self.first, agent: "agt_cli", outcome: .stopped, reason: .replaced, planned: 1,
                denied: 0),
            mode: .rehearsal)
        #expect(line == AppText.replacedResult)
    }
}

/// F185 (§ 1.2): app channel 1.3, `replaced` only with `stopped`, in the Swift codec.
@Suite struct TaskReplaceCodecTests {
    static let fixtures = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .appendingPathComponent("../../../protocol/app/fixtures").standardizedFileURL

    static func line(_ name: String) throws -> Data {
        Data(try Data(contentsOf: fixtures.appendingPathComponent(name)).dropLast())
    }

    @Test func stoppedReplacedDecodes() throws {
        guard
            case .result(let r) = try AppChannelCodec.decode(
                try Self.line("valid/result_stopped_replaced.json"))
        else {
            Issue.record()
            return
        }
        #expect(r.outcome == .stopped && r.reason == .replaced)
    }

    @Test(arguments: ["invalid/result_done_replaced.json", "invalid/result_failed_replaced.json"])
    func replacedWithAnotherOutcomeIsRefused(_ name: String) throws {
        let line = try Self.line(name)
        #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(line) }
    }
}
