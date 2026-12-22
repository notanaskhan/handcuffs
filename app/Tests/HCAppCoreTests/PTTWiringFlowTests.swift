import Foundation
import Testing

@testable import HCAppCore

/// F102 contract § 5.1 step 1 (evaluator item 3, "PTTWiringFlowTests"): push-to-talk through the real
/// `SessionHost` (fake launcher and channel): a press sends a `listen` line (a second press ends it) on the tree's channel, and `mic` /
/// `heard` from the brain reach PTTModel through `onVoice`, all the way to one task on the same channel.
@Suite struct PTTWiringFlowTests {
    final class Flow {
        let rig = Rig()
        let bar: TaskBarModel
        let driver: TaskBarDriver
        let ptt: PTTModel
        let workspace = FakeWorkspace(front: Apps.notes, apps: [Apps.notes])

        init() {
            bar = TaskBarModel(workspace: workspace, ids: CountingIDs(), selfIDs: [])
            var perform: ([TaskBarModel.Effect]) -> Void = { _ in }
            driver = TaskBarDriver(model: bar, stop: {}, host: rig.host, present: { _ in })
            ptt = PTTModel(
                bar: bar, ids: CountingUtterances(), mic: FakeMic(), scheduler: rig.scheduler,
                perform: { perform($0) })
            ptt.now = { 0 }
            driver.voice = ptt
            let driver = driver
            perform = { driver.perform($0) }
            let ptt = ptt
            rig.host.onVoice = { message in driver.perform(ptt.voice(message)) }
            rig.ready()
            bar.snapshot(rig.snapshot)
        }

        var sent: [AppChannelCodec.AppMessage] { rig.launcher.channel.sent }

        /// Tap to start: the second press of the voice key, well after the first.
        func pressAgain() {
            ptt.now = { 10 }
            driver.perform(ptt.press(captured: workspace.frontmost()))
        }
    }

    static let utt = "utt_00000000000000000001"

    @Test func aPressGoesOutOnTheTreesChannelAndTheReportsComeBack() {
        let flow = Flow()
        flow.driver.perform(flow.ptt.press(captured: flow.workspace.frontmost()))
        #expect(flow.sent.last == .listen(id: Self.utt, op: .start, app: "com.apple.Notes"))
        flow.rig.launcher.channel.deliver(.mic(.init(id: Self.utt, state: .listening, reason: nil)))
        #expect(flow.ptt.indicator == .listening)
        flow.pressAgain()
        #expect(flow.sent.last == .listen(id: Self.utt, op: .end, app: nil))
        flow.rig.launcher.channel.deliver(.heard(.init(id: Self.utt, final: true, text: "click Increment")))
        flow.rig.launcher.channel.deliver(.mic(.init(id: Self.utt, state: .finished, reason: nil)))
        #expect(
            flow.sent.last
                == .task(id: "tsk_0000000000000001", text: "click Increment", app: "com.apple.Notes"))
        #expect(flow.ptt.indicator == .off)
    }

    @Test func listenEndAndCancelGoOutWhateverThePhase() {
        let flow = Flow()
        flow.driver.perform(flow.ptt.press(captured: flow.workspace.frontmost()))
        flow.rig.launcher.channel.state(.working, seq: 2, app: "Notes")
        flow.bar.snapshot(flow.rig.snapshot)
        flow.pressAgain()
        #expect(flow.sent.last == .listen(id: Self.utt, op: .end, app: nil))
    }
}
