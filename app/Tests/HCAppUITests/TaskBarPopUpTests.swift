import AppKit
import Testing

@testable import HCAppCore
@testable import HCAppUI

/// Security review LOW: the popups must not dedupe titles (that shifts indexes, so a pick could select another
/// app or row than the one shown). Every item carries its model index as its tag, and two apps with the same name
/// are told apart by bundle id.
@MainActor
@Suite struct TaskBarPopUpTests {
    final class TwoNotes: TaskWorkspace {
        static let a = TaskApp(pid: 1, bundleID: "com.apple.Notes", name: "Notes", isRegular: true)
        static let b = TaskApp(pid: 2, bundleID: "com.example.Notes", name: "Notes", isRegular: true)
        func frontmost() -> TaskApp? { Self.a }
        func running() -> [TaskApp] { [Self.a, Self.b] }
        func isRunning(_ app: TaskApp) -> Bool { true }
    }

    final class CountingIDs: TaskIDSource {
        private var n = 0
        func next() -> String {
            n += 1
            return "tsk_000000000000000\(n)"
        }
    }

    static func send(_ popUp: NSPopUpButton) throws -> Bool {
        let action = try #require(popUp.action)
        return NSApplication.shared.sendAction(action, to: popUp.target, from: popUp)
    }

    @Test func sameNamedAppsKeepTheirOwnIndexes() throws {
        let model = TaskBarModel(workspace: TwoNotes(), ids: CountingIDs(), selfIDs: [])
        _ = model.open(captured: TwoNotes.a)
        let view = TaskBarViewModel(model)
        #expect(Set(view.targetChoices).count == 2)
        #expect(view.targetChoices.contains { $0.contains("com.example.Notes") })
        var got: [TaskBarViewModel.Action] = []
        let renderer = TaskBarRenderingTests.renderer { got.append($0) }
        renderer.render(view)
        #expect(renderer.targetPopUp.numberOfItems == 2)
        let second = try #require(model.targets.firstIndex(of: TwoNotes.b))
        #expect(renderer.targetPopUp.selectItem(withTag: second))
        #expect(try Self.send(renderer.targetPopUp))
        #expect(got == [.chooseTarget(second)])
    }

    @Test func identicalHistoryRowsKeepTheirOwnIndexes() throws {
        let model = TaskBarModel(workspace: TwoNotes(), ids: CountingIDs(), selfIDs: [])
        model.snapshot(
            SessionHost.Snapshot(phase: .ready, mode: .rehearsal, agentName: nil, unexpectedLive: false))
        _ = model.open(captured: TwoNotes.a)
        for n in 1...2 {
            model.edit("same")
            _ = model.submit()
            model.task(
                .brain(
                    .result(
                        AppChannelCodec.TaskResult(
                            task: "tsk_000000000000000\(n)", agent: "agt_cli", outcome: .done, reason: nil,
                            planned: 1, denied: 0))))
        }
        var got: [TaskBarViewModel.Action] = []
        let renderer = TaskBarRenderingTests.renderer { got.append($0) }
        renderer.render(TaskBarViewModel(model))
        #expect(renderer.historyPopUp.numberOfItems == 3)  // the title and both rows
        #expect(renderer.historyPopUp.selectItem(withTag: 1))
        #expect(try Self.send(renderer.historyPopUp))
        #expect(got == [.chooseHistory(1)])
    }
}
