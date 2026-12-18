import Foundation
import Testing

@testable import HCAppCore

/// F102 (§ 0.3): a "Push-to-talk key" submenu after the task bar's, one row per preset, Stop still first.
@Suite struct PushToTalkMenuTests {
    @Test func theSubmenuListsThePresetsWithTheirActions() {
        let rows = PushToTalk.presets.enumerated().map {
            MenuModel.ShortcutRow(title: $0.element.title, checked: $0.offset == 0, enabled: true)
        }
        let snapshot = SessionHost.Snapshot(
            phase: .ready, mode: .rehearsal, agentName: "cli", unexpectedLive: false)
        let menu = MenuModel(snapshot, build: "ad-hoc signed", shortcuts: [], pushToTalk: rows)
        let item = menu.items.first { $0.title == AppText.pushToTalkMenu }
        #expect(
            item?.children.map(\.action)
                == [.pushToTalkKey(0), .pushToTalkKey(1), .pushToTalkKey(2), .pushToTalkKey(3)])
        #expect(item?.children.first?.checked == true)
        let stop = menu.items.firstIndex { $0.action == .stop } ?? 99
        let ptt = menu.items.firstIndex { $0.title == AppText.pushToTalkMenu } ?? -1
        #expect(stop < ptt)
        #expect(MenuModel(snapshot, build: "x").items.allSatisfy { $0.title != AppText.pushToTalkMenu })
    }
}
