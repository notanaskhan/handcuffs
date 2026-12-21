import Foundation
import Testing

@testable import HCAppCore

/// F188 (contract D6, Rev 1 item 4, Rev 2 item 6): app channel 1.6 `state.labels` (exactly `sends` and
/// `spends`, both bools; absent allowed), the snapshot keeps it, and the menu shows the fixed-text line.
@Suite struct LabelsLineTests {
    static func line(_ labels: String) -> Data {
        Data(
            (#"{"v":1,"type":"state","body":{"seq":1,"phase":"ready","mode":"rehearsal","agent":{"id":"agt_cli","name":"cli"},"app":null"#
                + labels + "}}").utf8)
    }

    @Test func labelsDecodeWhenPresent() throws {
        let line = try ModelTests.fixture("valid/state_labels.json").dropLast()
        guard case .state(let state) = try AppChannelCodec.decode(Data(line)) else {
            Issue.record()
            return
        }
        #expect(state.labels == AppChannelCodec.Labels(sends: true, spends: true))
        guard
            case .state(let off) = try AppChannelCodec.decode(
                Self.line(#","labels":{"sends":true,"spends":false}"#))
        else {
            Issue.record()
            return
        }
        #expect(off.labels == AppChannelCodec.Labels(sends: true, spends: false))
    }

    @Test func aStateWithoutLabelsDecodesWithNone() throws {
        guard case .state(let state) = try AppChannelCodec.decode(Self.line("")) else {
            Issue.record()
            return
        }
        #expect(state.labels == nil)
    }

    @Test(arguments: [
        #","labels":{"sends":true}"#, #","labels":{"spends":true}"#, #","labels":{}"#,
        #","labels":{"sends":true,"spends":true,"reads":true}"#, #","labels":{"sends":1,"spends":true}"#,
        #","labels":{"sends":true,"spends":"false"}"#, #","labels":null"#, #","labels":[true,true]"#,
        #","labels":{"sends":true,"spends":null}"#,
    ])
    func malformedLabelsAreRefused(labels: String) {
        #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(Self.line(labels)) }
    }

    @Test(arguments: [true, false], [true, false])
    func theLineIsFixedText(sends: Bool, spends: Bool) {
        let on = "on (asks once)"
        #expect(
            AppText.labelsLine(sends: sends, spends: spends)
                == "Sends: \(sends ? on : "off") · Spends: \(spends ? on : "off")")
    }

    @Test func theSnapshotKeepsTheLabelsAndTheMenuShowsThemUnderTheModeLine() {
        let rig = Rig()
        rig.host.start()
        #expect(MenuModel(rig.snapshot, build: "x").items.allSatisfy { !$0.title.hasPrefix("Sends:") })
        rig.launcher.channel.deliver(
            .state(
                AppChannelCodec.State(
                    seq: 1, phase: .ready, mode: .rehearsal, agentID: "agt_cli", agentName: "cli", app: nil,
                    labels: AppChannelCodec.Labels(sends: true, spends: false))))
        #expect(rig.snapshot.labels == AppChannelCodec.Labels(sends: true, spends: false))
        let model = MenuModel(rig.snapshot, build: "x")
        #expect(model.items[1].title == AppText.rehearsalLine)
        #expect(model.items[2].title == "Sends: on (asks once) · Spends: off" && !model.items[2].enabled)
    }
}
