import AppKit
import Darwin
import Testing

@testable import HCAppCore
@testable import HCAppUI

/// F180: the task bar's AppKit layer, off-screen (the panel is never ordered front; no event loop).
@MainActor
@Suite struct TaskBarPanelTests {
    @Test func theNonActivatingConfiguration() {
        let panel = TaskBarPanel()
        #expect(TaskBarPanel.styleMask.contains(.nonactivatingPanel))
        #expect(panel.styleMask.contains(.nonactivatingPanel))
        #expect(panel.canBecomeKey && !panel.canBecomeMain)
        #expect(panel.isFloatingPanel && panel.level == .floating)
        #expect(!panel.hidesOnDeactivate && !panel.becomesKeyOnlyIfNeeded)
        #expect(panel.collectionBehavior.contains([.canJoinAllSpaces, .fullScreenAuxiliary, .transient]))
        #expect(!panel.isReleasedWhenClosed && !panel.isVisible)
    }

    @Test func escapeCallsTheCloseHandlerOnly() {
        let panel = TaskBarPanel()
        var escapes = 0
        panel.onEscape = { escapes += 1 }
        panel.cancelOperation(nil)
        #expect(escapes == 1)
    }
}

final class UIWorkspace: TaskWorkspace {
    let app: TaskApp
    init(_ app: TaskApp) { self.app = app }
    func frontmost() -> TaskApp? { app }
    func running() -> [TaskApp] { [app] }
    func isRunning(_ app: TaskApp) -> Bool { true }
}

final class UIIDs: TaskIDSource {
    func next() -> String { "tsk_0000000000000001" }
}

@MainActor
@Suite struct TaskBarRenderingTests {
    static func renderer(_ handle: @escaping (TaskBarViewModel.Action) -> Void = { _ in }) -> TaskBarRenderer
    {
        TaskBarRenderer(
            panel: TaskBarPanel(), actions: TaskBarActions(handle: handle, edited: { _ in }, escape: {}))
    }

    static let hostile = "LIVE \u{202E}[x](https://evil.example) <b>hi</b>\n**Done**"

    static func hostileModel() -> TaskBarModel {
        let app = TaskApp(pid: 9, bundleID: "com.example.Hostile", name: hostile, isRegular: true)
        let model = TaskBarModel(workspace: UIWorkspace(app), ids: UIIDs(), selfIDs: [])
        model.snapshot(
            SessionHost.Snapshot(phase: .ready, mode: .rehearsal, agentName: hostile, unexpectedLive: false))
        _ = model.open(captured: app)
        model.edit("go")
        _ = model.submit()
        model.task(
            .brain(
                .progress(
                    AppChannelCodec.Progress(
                        task: "tsk_0000000000000001", agent: "agt_cli", app: "com.example.Hostile", step: 1,
                        verb: .tap, kind: .wouldDo, label: hostile))))
        return model
    }

    @Test func everyLineIsPlainUnselectableText() {
        let renderer = Self.renderer()
        let view = TaskBarViewModel(Self.hostileModel())
        renderer.render(view)
        let labels =
            [renderer.modeLabel, renderer.targetLabel, renderer.reasonLabel, renderer.noticeLabel]
            + renderer.linesStack.arrangedSubviews.compactMap { $0 as? NSTextField }
        #expect(renderer.linesStack.arrangedSubviews.count == view.lines.count)
        for label in labels {
            #expect(!label.isEditable && !label.isSelectable && !label.allowsEditingTextAttributes)
            let text = label.attributedStringValue
            var links = 0
            text.enumerateAttribute(.link, in: NSRange(location: 0, length: text.length)) { value, _, _ in
                if value != nil { links += 1 }
            }
            #expect(links == 0)
            #expect(!label.stringValue.unicodeScalars.contains { AppText.isHidden($0) || $0 == "\n" })
        }
        #expect(renderer.modeLabel.stringValue == AppText.rehearsalLine)
        #expect(!renderer.field.allowsEditingTextAttributes && !renderer.field.importsGraphics)
    }

    @Test func theStatusButtonIsUnchangedByAHostileProgressLine() {  // G-A3 re-run with the bar in use
        _ = Self.hostileModel()
        let look = StatusButtonRenderer.look(mode: .rehearsal, phase: .working(app: Self.hostile))
        #expect(look.title == StatusButtonRenderer.rehearsalTitle)
        #expect(
            look.accessibilityLabel.hasPrefix(AppText.rehearsalLabel)
                && !look.accessibilityLabel.contains("evil"))
    }

    @Test func buttonsRouteTheirActions() throws {
        var got: [TaskBarViewModel.Action] = []
        let renderer = Self.renderer { got.append($0) }
        renderer.render(TaskBarViewModel(Self.hostileModel()))
        for button in [renderer.submitButton, renderer.stopButton] {
            let action = try #require(button.action)
            #expect(NSApplication.shared.sendAction(action, to: button.target, from: button))
        }
        #expect(got == [.submit, .stop])
        #expect(renderer.stopButton.isEnabled)
    }

    /// The read end is non-blocking (and the test time-limited), so a Stop that writes nothing (mutant M19)
    /// fails at once instead of hanging the run.
    @Test(.timeLimit(.minutes(1)))
    func theStopButtonWritesTheStopByteLikeTheMenu() throws {  // test step 8: one stop route
        for phase: SessionHost.Phase in [
            .starting, .ready, .working(app: "Notes"), .stopping, .failed(.noBrain),
        ] {
            var fds: [Int32] = [0, 0]
            #expect(pipe(&fds) == 0)
            #expect(fcntl(fds[0], F_SETFL, fcntl(fds[0], F_GETFL) | O_NONBLOCK) == 0)
            defer {
                close(fds[0])
                close(fds[1])
            }
            let line = StopLine(fd: fds[1])
            let stop: () -> Void = { line.writeStop() }  // the closure AppDelegate gives both menu and bar
            let model = TaskBarModel(
                workspace: UIWorkspace(TaskApp(pid: 1, bundleID: "a.b", name: "A", isRegular: true)),
                ids: UIIDs(), selfIDs: [])
            model.snapshot(
                SessionHost.Snapshot(phase: phase, mode: .rehearsal, agentName: nil, unexpectedLive: false))
            let driver = TaskBarDriver(model: model, stop: stop, host: nil) { _ in }
            let renderer = Self.renderer { driver.handle($0) }
            renderer.render(TaskBarViewModel(model))
            let action = try #require(renderer.stopButton.action)
            #expect(
                NSApplication.shared.sendAction(
                    action, to: renderer.stopButton.target, from: renderer.stopButton))
            var byte: UInt8 = 0
            #expect(read(fds[0], &byte, 1) == 1 && byte == 0x73)
            let menu = NSMenu()
            let actions = MenuActions(stop: stop, retry: {}, quit: {})
            MenuRenderer.render(
                MenuModel(
                    SessionHost.Snapshot(
                        phase: phase, mode: .rehearsal, agentName: nil, unexpectedLive: false), build: "x"),
                into: menu, actions: actions)
            let item = try #require(menu.items.first { $0.title == AppText.stop })
            #expect(NSApplication.shared.sendAction(item.action!, to: item.target, from: item))
            #expect(read(fds[0], &byte, 1) == 1 && byte == 0x73)
        }
    }

    @Test func theMenuHasTypeATaskAndTheShortcutSubmenu() throws {
        var opened = 0
        var chosen: [Int] = []
        let menu = NSMenu()
        let rows = [
            MenuModel.ShortcutRow(title: "⌃⌥Space", checked: true, enabled: true),
            MenuModel.ShortcutRow(title: "None", checked: false, enabled: true),
        ]
        let actions = MenuActions(  // menu items hold their target weakly
            stop: {}, retry: {}, quit: {}, openTaskBar: { opened += 1 }, shortcut: { chosen.append($0) })
        MenuRenderer.render(MenuModel(.initial, build: "x", shortcuts: rows), into: menu, actions: actions)
        let open = try #require(menu.items.first { $0.title == AppText.typeATask })
        #expect(open.isEnabled && NSApplication.shared.sendAction(open.action!, to: open.target, from: open))
        let sub = try #require(menu.items.first { $0.title == AppText.shortcutMenu }?.submenu)
        #expect(sub.items.map(\.title) == ["⌃⌥Space", "None"] && sub.items[0].state == .on)
        #expect(
            NSApplication.shared.sendAction(sub.items[1].action!, to: sub.items[1].target, from: sub.items[1])
        )
        #expect(opened == 1 && chosen == [1])
    }
}
