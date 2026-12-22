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
            #expect(Self.readByte(fds[0]) == 0x73)
        }
    }

    /// One byte from `fd` within 2 s, or nil: never blocks (a missing write fails, it doesn't hang).
    static func readByte(_ fd: Int32) -> UInt8? {
        _ = fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK)
        var poller = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
        guard poll(&poller, 1, 2000) == 1 else { return nil }
        var byte: UInt8 = 0
        return read(fd, &byte, 1) == 1 ? byte : nil
    }

    final class FakeControl: SessionControl {
        var calls: [String] = []
        func stop() { calls.append("stop") }
        func retry() { calls.append("retry") }
    }

    @Test func theAppsWiringSendsStopAndRetryToTheHost() throws {  // M35b
        let control = FakeControl()
        var quits = 0
        let actions = MenuActions(control: control, quit: { quits += 1 })
        let menu = NSMenu()
        let model = MenuModel(
            SessionHost.Snapshot(
                phase: .failed(.wontStart), mode: .rehearsal, agentName: nil, unexpectedLive: false),
            build: "x")
        MenuRenderer.render(model, into: menu, actions: actions)
        for title in [AppText.stop, AppText.retry, AppText.quit] {
            let item = try #require(menu.items.first { $0.title == title })
            #expect(NSApplication.shared.sendAction(try #require(item.action), to: item.target, from: item))
        }
        #expect(control.calls == ["stop", "retry"] && quits == 1)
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

    /// Graphite: Live (every launch, ADR 0063) and Rehearsal differ by fixed text, never colour alone; the Tile's
    /// state shows in the glyph and the accessibility label, from enums only.
    @Test func statusButtonLooksDifferByText() {
        for phase in Self.phases {
            for tile in TileState.allCases {
                let rehearsal = StatusButtonRenderer.look(
                    mode: .rehearsal, phase: phase, mic: .off, tile: tile)
                let live = StatusButtonRenderer.look(mode: .live, phase: phase, mic: .off, tile: tile)
                #expect(rehearsal.title == StatusButtonRenderer.rehearsalTitle && live.title.isEmpty)
                #expect(rehearsal.tile == tile && live.tile == tile)
                let heard = tile == .listening
                #expect(
                    rehearsal.accessibilityLabel
                        == (heard ? AppText.listeningLabel : "\(AppText.rehearsalLabel), \(tile.spoken)"))
                #expect(
                    live.accessibilityLabel
                        == (heard ? AppText.listeningLabel : "\(AppText.liveLabel), \(tile.spoken)"))
            }
        }
    }

    @Test func theTileImageIsATemplateExceptTheNeedsYouBadge() {
        for tile in TileState.allCases {
            for dark in [false, true] {
                let image = TileImage.status(tile, darkBar: dark)
                #expect(image.size == NSSize(width: 18, height: 18))
                #expect(image.isTemplate == (tile != .needsYou), "\(tile)")
            }
        }
    }

    @Test func aHostileAppNameNeverReachesTheButton() {
        let snapshot = SessionHost.Snapshot(
            phase: .working(app: "LIVE \u{202E}"), mode: .rehearsal, agentName: "LIVE", unexpectedLive: false)
        let model = MenuModel(snapshot, build: "x")
        let look = StatusButtonRenderer.look(mode: model.mode, phase: model.phase)
        #expect(
            look.title == StatusButtonRenderer.rehearsalTitle && !look.accessibilityLabel.contains("LIVE"))
    }
}
