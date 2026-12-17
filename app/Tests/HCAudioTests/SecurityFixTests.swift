import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// Security review fixes: an interrupt or the latch during start-up can't leave the mic running, the
/// controller never listens without an utterance, and a partial built before a cancel isn't sent.
extension HCAudioTests {
    /// HIGH: a device change fired from inside `start` must not leave an unstoppable mic.
    @Test func anInterruptDuringStartLeavesNothingRunning() async {
        let rig = Rig()
        rig.audio.interruptDuringStart = .configurationChanged
        let status = await rig.controller.begin()
        #expect(status == .audioFailed(code: AudioBackendError.configurationChanged.code))
        await settle()
        #expect(!rig.audio.isRunning)
        #expect(rig.controller.invariantHolds)
        #expect(rig.log.calls.contains("cancel"))
        #expect(rig.sent.all.isEmpty)
        rig.audio.interruptDuringStart = nil
        #expect(await rig.controller.begin() == .listening)
    }

    @Test func theLatchAndATickAfterAnInterruptedStartStopTheMic() async {
        let rig = Rig()
        rig.audio.interruptDuringStart = .configurationChanged
        _ = await rig.controller.begin()
        rig.latch.set()
        rig.controller.tick()
        await settle()
        #expect(!rig.audio.isRunning)
        #expect(rig.controller.invariantHolds)
        #expect(rig.sent.all.isEmpty)
        #expect(await rig.controller.begin() == .refused(.stopped))
    }

    @Test func theLatchSetInsideStartStopsTheMic() async {
        let rig = Rig()
        let latch = rig.latch
        rig.audio.duringStart = { latch.set() }
        #expect(await rig.controller.begin() == .stopped)
        await settle()
        #expect(!rig.audio.isRunning)
        #expect(rig.log.calls.suffix(3) == ["start", "stop", "cancel"])
        #expect(rig.controller.invariantHolds)
    }

    @Test func aSeenLatchAlwaysStopsTheAudio() {
        let rig = Rig()
        rig.latch.set()
        rig.controller.tick()
        rig.controller.stopNow()
        #expect(rig.log.calls.filter { $0 == "stop" }.count == 2)
    }

    /// LOW: a cancel that lands after a partial is built but before it is sent wins.
    @Test func aPartialBuiltBeforeACancelIsNotSent() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        let controller = rig.controller
        // result() reads the latch once under the lock; deliver() reads it again before sending: cancel there.
        rig.latch.hookOnRead = rig.latch.readCount + 2
        rig.latch.hook = { controller.cancel() }
        session.yield(.fake("add", startMs: 0, endMs: 400))
        await eventually { rig.controller.resultsHandled == 1 }
        await settle()
        #expect(rig.sent.all.isEmpty)
        #expect(rig.statuses.all.last == .cancelled)
    }

    /// Invariant: whatever the fakes do, the controller never listens or finishes without an utterance.
    @Test func listeningAlwaysHasAnUtterance() async {
        var seed: UInt64 = 0x9E37_79B9_7F4A_7C15
        func next(_ bound: Int) -> Int {
            seed ^= seed << 13
            seed ^= seed >> 7
            seed ^= seed << 17
            return Int(seed % UInt64(bound))
        }
        let rig = Rig()
        let controller = rig.controller
        for _ in 0..<400 {
            switch next(11) {
            case 0, 1:
                rig.audio.interruptDuringStart = next(3) == 0 ? .configurationChanged : nil
                _ = await controller.begin()
            case 2: controller.end()
            case 3: controller.cancel()
            case 4: controller.tick()
            case 5: rig.audio.deliver(ms: 100)
            case 6: rig.audio.interrupt(.configurationChanged)
            case 7: rig.session?.yield(.fake("w\(next(50))", startMs: 0, endMs: Int64(next(900)) + 1))
            case 8: rig.session?.endStream()
            case 9: rig.clock.advance(by: .milliseconds(next(2000)))
            default: rig.session?.failStream(.failed(code: 9))
            }
            await Task.yield()
            #expect(controller.invariantHolds)
        }
        controller.stopNow()
        await settle()
        #expect(controller.invariantHolds)
        #expect(!rig.audio.isRunning)
    }
}
