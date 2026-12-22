import Foundation
import Testing

@testable import HCAppCore

/// F102 (contract Rev 2 R6): push-to-talk's watchdog, anchored to the client's last report: on expiry
/// `listen{cancel}`, then the menu's Stop; the indicator turns off only when the tree is gone. Split from
/// PTTModelTests (file size).
@Suite struct PTTWatchdogTests {
    // --- the watchdog (Rev 2 R6) ------------------------------------------------------------------------------

    @Test func silenceAfterThePressCancelsThenStops() {
        let rig = PTTModelTests.Rig()
        rig.press()
        rig.scheduler.advance(PTTWatchdog.startWindow - 0.1)
        #expect(rig.listens.count == 1)
        rig.scheduler.advance(0.2)
        #expect(rig.listens.last == .listen(id: PTTModelTests.first, op: .cancel, app: nil))
        rig.scheduler.advance(PTTWatchdog.cancelGrace + 0.1)
        #expect(rig.bar.stops == 1)  // the menu's Stop route (mutant 6)
        #expect(rig.ptt.indicator != .off)  // off only once the tree is gone
        rig.bar.driver.perform(rig.ptt.treeEnded())
        #expect(rig.ptt.indicator == .off)
    }

    @Test func theWindowFollowsTheLastClientReport() {  // mutant 27
        let rig = PTTModelTests.Rig()
        rig.press()
        rig.scheduler.advance(2)
        rig.mic(.listening)
        rig.heard("long", final: false)  // words, so the no-speech window doesn't end it
        rig.scheduler.advance(2)
        rig.release()
        rig.scheduler.advance(30)
        rig.mic(.finishing)
        rig.scheduler.advance(1)
        rig.heard("long", final: true)
        rig.mic(.finished)
        rig.scheduler.advance(60)
        #expect(
            !rig.listens.contains(.listen(id: PTTModelTests.first, op: .cancel, app: nil))
                && rig.bar.stops == 0)
    }

    @Test func silenceWhileListeningCancelsAfterTheListeningWindow() {
        let rig = PTTModelTests.Rig()
        rig.press()
        rig.mic(.listening)
        rig.heard("long", final: false)  // words, then quiet: the app ends it; the client never answers
        rig.scheduler.advance(PTTWatchdog.listeningWindow - 0.1)
        #expect(
            rig.listens == [
                .listen(id: PTTModelTests.first, op: .start, app: "com.apple.Notes"),
                .listen(id: PTTModelTests.first, op: .end, app: nil),
            ])
        rig.scheduler.advance(0.2)
        #expect(rig.listens.last == .listen(id: PTTModelTests.first, op: .cancel, app: nil))
        rig.mic(.cancelled)
        rig.scheduler.advance(10)
        #expect(rig.bar.stops == 0)
    }

    @Test func silenceWhileFinishingCancelsAfterTheFinishingWindow() {
        let rig = PTTModelTests.Rig()
        rig.press()
        rig.mic(.listening)
        rig.release()
        rig.mic(.finishing)
        rig.scheduler.advance(PTTWatchdog.finishingWindow + 0.1)
        #expect(rig.listens.last == .listen(id: PTTModelTests.first, op: .cancel, app: nil))
    }

    @Test func theWindowsAreTheContractsNumbers() {
        #expect(PTTWatchdog.startWindow == 10 && PTTWatchdog.listeningWindow == 36.5)
        #expect(PTTWatchdog.finishingWindow == 4.5 && PTTWatchdog.cancelGrace == 2)
    }
}
