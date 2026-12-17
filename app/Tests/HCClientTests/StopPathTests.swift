import Darwin
import Dispatch
import Foundation
import HCAppCore
import HCClient
import HCProtocol
import HCStop
import Testing

/// F101 test step 2, end to end across the two processes' code (one test process, a real pipe): the menu's Stop
/// (`HCAppCore.StopLine`, as `SessionHost.stop()` writes it) reaches the client's `AppStopLine`, which takes the
/// double-Esc path (`StopTapMonitor` → `StopRelease.handler` → `SessionGuard.latched` → the acknowledger's wire
/// `stop` on a recording send, the FakeBridge). The traces are equal apart from the reason and the source.
@Suite(.serialized) struct StopPathTests {
    static func run(_ stop: (TapRig) -> Void, backend: Bool = true) -> TapRig {
        let rig = TapRig(backend: backend)
        rig.monitor.start()
        rig.holdCmd()
        stop(rig)
        #expect(rig.waitForRelease())
        return rig
    }

    static func viaTheMenu(_ rig: TapRig) {
        var fds: [Int32] = [0, 0]
        precondition(pipe(&fds) == 0)
        let line = StopLine(fd: fds[1])  // the app's end, exactly as SessionHost writes it
        AppStopLine.open(fds[0]).watch(
            queue: DispatchQueue(label: "test.stop-path"), onStop: { rig.monitor.manualStop() }, onGone: {})
        line.writeStop()
    }

    @Test(arguments: [true, false])
    func theMenuStopAndTheGestureTakeTheSamePath(backend: Bool) {
        let gesture = Self.run({ $0.doubleEsc() })
        let menu = Self.run(Self.viaTheMenu, backend: backend)
        #expect(gesture.stopSources == [.gesture] && menu.stopSources == [.button])
        #expect(gesture.latch.reason == .doubleEsc && menu.latch.reason == .manual)
        #expect(AppStopLineTests.neutral(menu.afterDowns) == AppStopLineTests.neutral(gesture.afterDowns))
        #expect(menu.afterDowns.first == "up command 4242")  // the held key is released first
        let sent = menu.sent.filter { if case .stop = $0.body { true } else { false } }
        #expect(sent.count == 1 && sent[0].agent == "agt_session")
    }
}
