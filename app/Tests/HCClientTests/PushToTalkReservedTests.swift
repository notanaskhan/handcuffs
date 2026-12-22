import Foundation
import HCAppCore
import HCAudio
import HCInput
import HCProtocol
import Testing

@testable import HCClient

/// F102 (contract § 3.3, Rev 2 R6/R16): the agent can never post a push-to-talk preset (F064 ladder row 17,
/// `wrong_app`), and the app's watchdog windows are pinned to the client's ListenConfig (HCAppCore can't import
/// HCAudio, G-A1, so the pin lives here).
struct PushToTalkReservedTests {
    @Test(arguments: ["ctrl+opt+v", "ctrl+opt+cmd+v", "ctrl+opt+cmd+m", "shift+ctrl+opt+v"])
    func thePushToTalkKeysAreRefused(_ combo: String) throws {  // mutant 16
        let rig = ActRig()
        let outcome = rig.answer(try rig.act(.keys(combo: combo)))
        #expect(outcome.status == .refused && outcome.reason == .wrongApp)
        #expect(rig.sink.attempts == 0)
    }

    @Test func plainPasteIsStillAllowed() throws {
        let combo = try #require(KeyCombo.parse("cmd+v"))
        #expect(!ReservedShortcuts.isReserved(combo, keycode: 9))
    }

    @Test func theWatchdogIsPinnedToTheClientsListenConfig() {  // R6, mutant 27
        let config = VoiceWiring<ContinuousClock>.liveConfig  // the client's live config (VoiceLive)
        #expect(config.endpointing.endpointAfter == nil && config.maxAudio == ListenConfig.voiceKey.maxAudio)
        func seconds(_ d: Duration) -> Double {
            Double(d.components.seconds) + Double(d.components.attoseconds) / 1e18
        }
        #expect(PTTWatchdog.margin == 3.0)
        #expect(
            PTTWatchdog.listeningWindow == seconds(config.backstop + config.finalizeTimeout)
                + PTTWatchdog.margin)
        #expect(PTTWatchdog.finishingWindow == seconds(config.finalizeTimeout) + PTTWatchdog.margin)
        #expect(PTTWatchdog.capSeconds == seconds(config.maxAudio))
        #expect(PTTWatchdog.startWindow > 2.0)
        #expect(PTTWatchdog.cancelGrace == 2.0)
    }
}
