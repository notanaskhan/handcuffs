import AppKit
import Darwin
import HCAppCore
import Testing

@testable import HCAppUI

/// F101: the AppKit layer, off-screen (no status bar, no event loop). The Stop item, invoked through its own
/// target/action, writes the stop byte to a real pipe (Rev 2 R8, M35). The status button shows Live by shape and
/// fixed text, never an untrusted string (test step 3, G-A3).
@MainActor
@Suite struct MenuRenderingTests {
    static let phases: [SessionHost.Phase] = [
        .starting, .ready, .working(app: "Notes"), .stopping, .failed(.noBrain), .failed(.wontStart),
        .otherSession, .quitting,
    ]

    @Test func theStopItemWritesTheByteInEveryPhase() throws {
        for phase in Self.phases {
            var fds: [Int32] = [0, 0]
            #expect(pipe(&fds) == 0)
            defer {
                close(fds[0])
                close(fds[1])
            }
            let line = StopLine(fd: fds[1])
            let actions = MenuActions(stop: { line.writeStop() }, retry: {}, quit: {})
            let menu = NSMenu()
            let model = MenuModel(
                SessionHost.Snapshot(phase: phase, mode: .rehearsal, agentName: "cli", unexpectedLive: false),
                build: "ad-hoc signed")
            MenuRenderer.render(model, into: menu, actions: actions)
            let stop = try #require(menu.items.first { $0.title == AppText.stop })
            #expect(stop.isEnabled && !menu.autoenablesItems)
            let action = try #require(stop.action)
            #expect(NSApplication.shared.sendAction(action, to: stop.target, from: stop))
            var byte: UInt8 = 0
            #expect(read(fds[0], &byte, 1) == 1 && byte == 0x73)
        }
    }

    @Test func theMenuMirrorsTheModel() {
        let menu = NSMenu()
        let model = MenuModel(.initial, build: "ad-hoc signed")
        MenuRenderer.render(model, into: menu, actions: MenuActions(stop: {}, retry: {}, quit: {}))
        let titles = menu.items.filter { !$0.isSeparatorItem }.map(\.title)
        #expect(titles == model.items.map(\.title))
        #expect(menu.items.first { $0.title == AppText.rehearsalLine }?.isEnabled == false)
        #expect(menu.items.first { $0.title == AppText.quit }?.keyEquivalent == "q")
    }

    @Test func statusButtonLooksDifferByShapeAndText() {
        for phase in Self.phases {
            let rehearsal = StatusButtonRenderer.look(mode: .rehearsal, phase: phase)
            let live = StatusButtonRenderer.look(mode: .live, phase: phase)
            #expect(rehearsal.title.isEmpty && rehearsal.symbol == StatusButtonRenderer.rehearsalSymbol)
            #expect(live.title == "LIVE" && live.symbol != rehearsal.symbol)
            #expect(rehearsal.accessibilityLabel == AppText.rehearsalLabel)
            #expect(live.accessibilityLabel == AppText.liveLabel)
        }
        #expect(
            NSImage(systemSymbolName: StatusButtonRenderer.rehearsalSymbol, accessibilityDescription: nil)
                != nil)
        #expect(
            NSImage(systemSymbolName: StatusButtonRenderer.liveSymbol, accessibilityDescription: nil) != nil)
    }

    @Test func aHostileAppNameNeverReachesTheButton() {
        let snapshot = SessionHost.Snapshot(
            phase: .working(app: "LIVE \u{202E}"), mode: .rehearsal, agentName: "LIVE", unexpectedLive: false)
        let model = MenuModel(snapshot, build: "x")
        let look = StatusButtonRenderer.look(mode: model.mode, phase: model.phase)
        #expect(look.title.isEmpty && !look.accessibilityLabel.contains("LIVE"))
    }
}
