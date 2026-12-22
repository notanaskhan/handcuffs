import Foundation
import Testing

@testable import HCAppCore

/// ADR 0065 amendment: a quick tap that heard nothing says to hold the key (PTTModelTests' rig).
extension PTTModelTests {
    /// Live 2026-12-22: a ~0.4 s tap records ~40 ms of audio. Nothing heard after a quick tap says to hold the key.
    @Test func aQuickTapThatHeardNothingSaysToHoldTheKey() {
        let rig = Rig()
        rig.hold = 0.4
        rig.press()
        rig.mic(.listening)
        rig.release()
        rig.mic(.finishing)
        rig.heard("", final: true)
        rig.mic(.finished)
        #expect(rig.bar.model.notice == AppText.holdWhileSpeaking)
        let words = Rig()  // a quick tap that did catch words is submitted as usual
        words.hold = 0.4
        words.press()
        words.release()
        words.heard("open notes", final: true)
        words.mic(.finished)
        #expect(words.tasks.count == 1)
        let noFinal = Rig()
        noFinal.hold = 1.4
        noFinal.press()
        noFinal.release()
        noFinal.mic(.finished)
        #expect(noFinal.bar.model.notice == AppText.holdWhileSpeaking)
        let long = Rig()
        long.hold = PTTModel.shortHold
        long.press()
        long.release()
        long.mic(.finished)
        #expect(long.bar.model.notice == AppText.didNotCatch)
    }
}
