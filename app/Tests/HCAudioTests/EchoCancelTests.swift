import Foundation
import HCAudio
import Testing

/// ADR 0083: the voice-processing silence watch and the per-device plan (pure; no device).
extension HCAudioTests {
    @Test func twoSecondsOfExactZerosFallBackOnce() {
        var watch = EchoWatch(sampleRate: 48_000)
        #expect(watch.limitFrames == 96_000)
        for _ in 0..<19 {
            do {
                let fell = watch.add(frames: 4_800, allZero: true)
                #expect(!fell)
            }
        }  // 1.9 s
        do {
            let fell = watch.add(frames: 4_800, allZero: true)
            #expect(fell)
        }  // 2.0 s: fall back
        do {
            let fell = watch.add(frames: 4_800, allZero: true)
            #expect(!fell)
        }  // once
        #expect(watch.settled)
    }

    @Test func anySoundSettlesTheWatchForGood() {
        var watch = EchoWatch(sampleRate: 16_000)
        do {
            let fell = watch.add(frames: 16_000, allZero: true)
            #expect(!fell)
        }  // 1 s of zeros (a quiet start)
        do {
            let fell = watch.add(frames: 160, allZero: false)
            #expect(!fell)
        }  // a real sample: voice processing works
        for _ in 0..<10 {
            do {
                let fell = watch.add(frames: 16_000, allZero: true)
                #expect(!fell)
            }
        }  // a muted mic later: no fallback
        #expect(watch.settled)
    }

    @Test func aDeviceThatFailedGetsTheRawMicUntilDevicesChange() {
        var plan = EchoPlan()
        #expect(plan.tries(42) && plan.tries(nil))
        plan.failed(on: 42)
        #expect(!plan.tries(42) && plan.tries(7) && plan.tries(nil))
        plan.failed(on: nil)  // unknown device: nothing remembered
        #expect(plan.failed == [42])
        plan.deviceChanged()
        #expect(plan.tries(42))
    }

    @Test func echoModeIsAClosedWireValue() {
        #expect(EchoMode(rawValue: "cancelled") == .cancelled && EchoMode(rawValue: "raw") == .raw)
        #expect(EchoMode(rawValue: "on") == nil)
    }
}
