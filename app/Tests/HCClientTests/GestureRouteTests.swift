import Dispatch
import Foundation
import HCClient
import HCProtocol
import HCStop
import HCStopTestSupport
import Testing

/// F035 (F065 note): the double-Esc stop takes the session-end path, so held keys, the wire `stop` and the
/// AX flag release all happen at once (contract "The gesture through the session-end path", Rev 2 item 2).
@Suite(.serialized) struct GestureRouteTests {
    @Test func doubleEscReleasesTellsOnceThenReleasesTheFlags() throws {
        let rig = TapRig()
        rig.monitor.start()
        rig.holdCmd()
        rig.doubleEsc()
        #expect(rig.waitForRelease())
        #expect(rig.latch.reason == .doubleEsc)
        #expect(
            rig.afterDowns == [
                "up command 4242", "log hc-client: stopped", "send gesture", "after double_esc",
            ])
        #expect(rig.stopSources == [.gesture])
        let message = rig.sent[0]
        #expect(message.agent == "agt_session")
        #expect(try HCMessage.decode(line: message.encodeCanonical()) == message)
    }

    @Test func latchedForAnotherReasonDoesNothing() {
        let rig = TapRig()
        rig.guardian.stop(.signal)
        rig.guardian.queue.sync {}
        rig.guardian.latched(.doubleEsc)
        rig.guardian.queue.sync {}
        #expect(rig.book.values == ["log hc-client: stopped: signal", "send signal", "after signal"])
    }

    @Test func latchedTwiceReleasesOnce() {
        let rig = TapRig()
        #expect(rig.latch.trigger(reason: .doubleEsc))
        rig.guardian.latched(.doubleEsc)
        rig.guardian.latched(.doubleEsc)
        rig.guardian.queue.sync {}
        #expect(rig.book.values == ["log hc-client: stopped", "send gesture", "after double_esc"])
    }

    /// Rev 2 item 2: a `stop` that loses the latch race schedules nothing, so the winner's hand-off still runs.
    @Test func aStopThatLosesTheLatchLeavesTheReleaseToTheGesture() {
        let rig = TapRig()
        rig.holdCmd()
        #expect(rig.latch.trigger(reason: .doubleEsc))  // the tap won
        rig.guardian.stop(.signal)  // loses: no release, no `stop{signal}`
        rig.guardian.queue.sync {}
        #expect(rig.afterDowns.isEmpty)
        rig.guardian.latched(.doubleEsc)
        rig.guardian.queue.sync {}
        #expect(
            rig.afterDowns == [
                "up command 4242", "log hc-client: stopped", "send gesture", "after double_esc",
            ])
        #expect(rig.stopSources == [.gesture])
    }

    @Test func aSignalBeforeTheGestureWinsAndTheGestureAddsNothing() {
        let rig = TapRig()
        rig.monitor.start()
        rig.guardian.stop(.signal)
        rig.doubleEsc()
        rig.settle()
        #expect(rig.latch.reason == .signal)
        #expect(rig.book.values == ["log hc-client: stopped: signal", "send signal", "after signal"])
    }

    @Test func latchedAfterLeaveHasExitedDoesNothing() {
        let rig = TapRig()
        #expect(rig.latch.trigger(reason: .doubleEsc))
        rig.guardian.leave(0)
        rig.guardian.latched(.doubleEsc)
        rig.guardian.queue.sync {}
        #expect(!rig.book.values.contains("log hc-client: stopped"))
        #expect(rig.stopSources.isEmpty)
        #expect(rig.book.values.filter { $0.hasPrefix("after") } == ["after exit"])
        #expect(rig.book.values.last == "exit 0")
    }

    @Test func aGestureRacingAPeerLossStopsOnce() {
        for _ in 0..<100 {
            let rig = TapRig()
            rig.monitor.start()
            DispatchQueue.concurrentPerform(iterations: 2) { index in
                if index == 0 { rig.doubleEsc() } else { rig.guardian.stop(.peerLost) }
            }
            #expect(rig.waitForRelease())
            rig.settle()
            #expect(rig.book.values.filter { $0.hasPrefix("log hc-client: stopped") }.count == 1)
            #expect(rig.stopSources.count <= 1)
            #expect(rig.book.values.filter { $0.hasPrefix("after") }.count == 1)
        }
    }
}
