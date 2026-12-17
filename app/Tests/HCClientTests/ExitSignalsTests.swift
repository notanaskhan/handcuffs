import Darwin
import Dispatch
import Foundation
import HCInput
import HCStop
import Testing

@testable import HCClient

/// F033 "Signals": SIG_IGN before the dispatch source, for TERM, INT and HUP; each ends the session with
/// 128 + signo through the guard. A fake installer only: no real signal reaches the test process.
@Suite(.serialized) struct ExitSignalsTests {
    @Test func ignoreComesBeforeTheSourceForEachWatchedSignal() {
        let installer = FakeSignalInstaller()
        ExitSignals.install(installer: installer) { _ in }
        #expect(
            installer.calls == [
                "ignore \(SIGTERM)", "watch \(SIGTERM)", "ignore \(SIGINT)", "watch \(SIGINT)",
                "ignore \(SIGHUP)",
                "watch \(SIGHUP)", "ignore \(SIGQUIT)", "watch \(SIGQUIT)", "ignore \(SIGUSR1)",
                "watch \(SIGUSR1)",
                "ignore \(SIGUSR2)", "watch \(SIGUSR2)",
            ])
    }

    @Test(arguments: [
        (SIGTERM, Int32(143)), (SIGINT, Int32(130)), (SIGHUP, Int32(129)), (SIGQUIT, Int32(131)),
        (SIGUSR1, Int32(158)), (SIGUSR2, Int32(159)),
    ])
    func eachSignalExitsWith128PlusItsNumber(_ signal: Int32, _ code: Int32) {
        let rig = GuardRig()
        rig.holdCmdShift()
        let installer = FakeSignalInstaller()
        ExitSignals.install(installer: installer) { signal in
            rig.guardian.leave(ExitSignals.exitCode(signal), reason: .signal)
        }
        installer.fire(signal)
        #expect(rig.waitForExit())
        #expect(
            rig.afterDowns
                == GuardTests.ups + [
                    "log hc-client: stopped: signal", "tell signal", "close", "exit \(code)",
                ])
    }

    @Test func twoSignalsBackToBackExitOnce() {
        let rig = GuardRig()
        let installer = FakeSignalInstaller()
        ExitSignals.install(installer: installer) { signal in
            rig.guardian.leave(ExitSignals.exitCode(signal), reason: .signal)
        }
        installer.fire(SIGTERM)
        installer.fire(SIGINT)
        #expect(rig.waitForExit())
        Thread.sleep(forTimeInterval: 0.1)
        #expect(rig.book.count("exit") == 1)
        #expect(rig.book.count("tell") == 1)
    }
}
