import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// F094: a seeded random walk over every F093 event plus speech/quiet chunks, the early finalize (done,
/// failed) and releases inside a pause. F093's own walk stays as it is beside this one.
extension HCAudioTests {
    @Test(arguments: [UInt64(0x9E37_79B9_7F4A_7C15), 0xD1B5_4A32_D192_ED03, 0x2545_F491_4F6C_DD1D])
    func theEndpointWalkKeepsEveryInvariant(seed start: UInt64) async {
        var seed = start
        func next(_ bound: Int) -> Int {
            seed ^= seed << 13
            seed ^= seed >> 7
            seed ^= seed << 17
            return Int(seed % UInt64(bound))
        }
        let rig = Rig()
        rig.speech.finalizeHangs = true
        let controller = rig.controller
        for _ in 0..<600 {
            switch next(16) {
            case 0, 1:
                rig.audio.interruptDuringStart = next(4) == 0 ? .configurationChanged : nil
                _ = await controller.begin()
            case 2: controller.end()
            case 3: controller.cancel()
            case 4: controller.tick()
            case 5: rig.audio.interrupt(.configurationChanged)
            case 6: rig.session?.yield(.fake("w\(next(50))", startMs: 0, endMs: Int64(next(900)) + 1))
            case 7: rig.session?.endStream()
            case 8: rig.clock.advance(by: .milliseconds(next(2000)))
            case 9: rig.session?.failStream(.failed(code: 9))
            case 10, 11: rig.speak(1 + next(3))
            case 12, 13: rig.pause(1 + next(6))
            case 14: rig.session?.resolveFinalizes(throwing: next(2) == 0 ? nil : .failed(code: 8))
            default: controller.stopNow()
            }
            await Task.yield()
            #expect(controller.invariantHolds)
            Self.checkFinals(rig, "seed \(start)", settled: false)
            for session in rig.speech.sessions {
                #expect(session.finalizeCalls.allSatisfy { $0.throughUs <= $0.fedUs })
            }
        }
        await settle()
        Self.checkFinals(rig, "seed \(start) settled")
        // The latch ends the walk: whatever the fakes still do, nothing more is sent.
        rig.latch.set()
        controller.tick()
        await settle()
        let sent = rig.sent.all.count
        for _ in 0..<50 {
            switch next(5) {
            case 0: rig.speak(1)
            case 1: rig.pause(5)
            case 2: rig.session?.resolveFinalizes(throwing: nil)
            case 3: rig.session?.yield(.fake("late", startMs: 0, endMs: 100, finalizedThroughMs: 100))
            default: controller.end()
            }
        }
        rig.session?.endStream()
        await settle()
        #expect(rig.sent.all.count == sent)
        #expect(controller.invariantHolds)
        #expect(controller.isIdle)
        #expect(!rig.audio.isRunning)
    }
}
