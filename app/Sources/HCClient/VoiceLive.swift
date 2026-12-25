import Dispatch
import HCAudio
import HCBridge
import HCProtocol
import HCStop

/// F102: the real push-to-talk wiring for `hc-client`: the real mic (status-only permission) and on-device
/// recognizer, the process's one stop latch, Private mode as HCAudio sees it, the probe and the ticker started.
extension VoiceWiring where C == ContinuousClock {
    /// The voice key's config: continuous listening until the second press, Esc or the 2-minute cap (ADR 0068
    /// amendment). The app's watchdog and countdown are pinned to it (PushToTalkReservedTests).
    static var liveConfig: ListenConfig { .voiceKey }

    /// `labels`: the front app's map labels (bound late by `ClientApp`, empty in Private mode); `log`: the
    /// client event log (the locale and hint-count lines).
    static func live(
        latch: StopLatch, privacy: PrivateLatch.State, send: @escaping @Sendable (HCMessage) -> Bool,
        labels: @escaping @Sendable () -> [String] = { [] }, log: ClientEventLog? = nil
    ) -> VoiceWiring<ContinuousClock> {
        let listenPrivacy: ListenPrivacy =
            switch privacy {
            case .off: .off
            case .app(let only): .app(only)
            case .invalid: .invalid
            }
        let voice = VoiceWiring(
            audio: RealAudioBackend(), speech: RealSpeechBackend(), clock: ContinuousClock(),
            config: liveConfig,
            privacy: listenPrivacy, isStopped: { latch.isStopped },
            uptimeNs: { Int64(clamping: DispatchTime.now().uptimeNanoseconds) }, send: send)
        let keyterms = liveKeyterms()
        voice.enableCloud(cloudSender(send: send, keyterms: keyterms))
        let hints = SpeechHintSource(
            terms: { keyterms.parts() }, labels: labels, onCounts: { log?.recordSpeechHints($0) })
        voice.controller.setHintSource { hints.current() }
        if let log { voice.observeProbe { log.recordSpeechLocale($0) } }
        voice.configure()
        return voice
    }
}

extension VoiceWiring {
    /// Installed app names and (only with Contacts already granted; never a prompt) first names, cached: the
    /// cloud keyterms and the on-device hints share it.
    static func liveKeyterms() -> KeytermSource {
        let catalog = AppCatalogBuilder.live()
        let store = EventKitStore()
        return KeytermSource(
            apps: { catalog.build().entries.compactMap(\.name) }, names: { store.firstNames(limit: $0) },
            contactsAllowed: { store.access(.contacts) == .granted })
    }

    /// ADR 0088: the real cloud audio sender: the bridge's backlog, keyterms from the installed apps and (only
    /// with Contacts granted) first names. Audio goes only to the brain socket; this process opens nothing else.
    static func cloudSender(
        send: @escaping @Sendable (HCMessage) -> Bool, keyterms: KeytermSource
    ) -> CloudAudioSender {
        CloudAudioSender(
            send: send, backlog: { HCBridge.HCClient.backlogBytes() }, keyterms: { keyterms.current() },
            uptimeNs: { Int64(clamping: DispatchTime.now().uptimeNanoseconds) })
    }

    /// The stop tap's `onStop` (F093 note 1, evaluator item 3): the latch is already set, so the mic closes
    /// first, then the held keys are released and the stop is acknowledged.
    static func stopHandler(
        voice: VoiceWiring, release: @escaping @Sendable (StopReason) -> Void
    ) -> @Sendable (StopReason) -> Void {
        { reason in
            voice.stopNow()
            release(reason)
        }
    }
}
