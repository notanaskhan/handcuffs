/// F102: every user-facing string of push-to-talk, in our own wording (ADR 0043). The transcript is shown only
/// through `AppText.sanitise(_:max:)`, after these fixed lines.
extension AppText {
    public static let listening = "Listening…"
    public static let finishing = "Finishing…"
    public static let didNotCatch = "Didn't catch that."
    public static let didNotHear = "Didn't hear anything."
    public static let alreadyListening = "Already listening."
    public static let allowMicrophone = "Allow the microphone, then press the key again"
    public static let microphoneOff =
        "Microphone access is off for handcuffs. Turn it on in System Settings › Privacy & Security › Microphone."
    public static let voiceNeedsOnDevice = "Voice in the app uses on-device speech only for now."
    public static let voiceNeedsRouting = "Voice needs a routing setup first."
    public static let speechNotReady = "On-device speech isn't ready on this Mac."
    public static let privateModeVoiceOff = "Private mode isn't set up correctly, so voice input is off."
    public static let voiceFailed = "Voice input didn't start. Try again."
    public static let voiceStopped = "Voice stopped: no answer from the session"
    public static let isTaskBarKey = "That key is the task bar shortcut"
    public static let pushToTalkMenu = "Voice key"
    /// Hands-free (ADR 0068 amendment 2026-12-23): the mode was turned off, or a spoken "stop" with nothing to
    /// stop.
    public static let listeningOff = "Stopped listening."
    public static let nothingToStop = "Nothing to stop."
    /// A press while Housefly spoke (barge-in): the speech stopped, the mic is still on; a second press turns it off.
    public static let stoppedTalking = "Stopped talking — still listening."
    /// ADR 0083 voice confirmation: what the caption says after a spoken answer to a card.
    public static let cardYes = "OK — going ahead."
    public static let cardNo = "Cancelled."
    public static let cardGaveUp = "Didn't catch an answer, so it's cancelled."
    /// Security pass B1: the answer words are only in the caption, never spoken.
    public static let cardSaySend =
        "Say \u{201C}send it\u{201D} or \u{201C}cancel\u{201D} — or click the card"
    public static let cardSayDelete =
        "Say \u{201C}delete it\u{201D} or \u{201C}cancel\u{201D} — or click the card"
    /// Security pass B2: without echo cancellation a spoken answer is refused; the card is clicked.
    public static let cardClickOnly =
        "I can\u{2019}t hear you clearly over the speaker \u{2014} click Allow on the card."
    /// Listening went off because the Mac locked or slept (ADR 0068 amendment 2026-12-24); a press turns it on.
    public static let listeningOffLocked =
        "Stopped listening: the Mac locked or slept. Press the key to listen again."
    /// The menu's help line for the voice key (a preset title such as "⌃⌥V"): hands-free listening.
    public static func voiceHelp(key: String, agent: String = AppText.defaultAgent) -> String {
        "Press \(key) to start listening; just talk — \(agent) acts when you pause. Press again to stop listening."
    }
    /// ADR 0088: the menu's privacy line while cloud speech is on (routing.toml `[stt] mode = "cloud"`).
    public static let speechCloudMenu =
        "Speech: Deepgram (cloud) \u{2014} while you talk, your audio and app and contact names are sent to "
        + "Deepgram, which is asked not to keep them"
    /// ADR 0088 security pass: the listening caption's mark while this utterance's audio goes to the cloud.
    public static let speechCloudMark = "cloud"
    /// The caption's line while listening (hands-free).
    public static func listeningPrompt(key: String) -> String {
        key.isEmpty
            ? "Listening — just talk, Esc to cancel"
            : "Listening — just talk; \(key) to stop listening, Esc to cancel"
    }
    /// The caption's line over the cap's last seconds.
    public static func sendingIn(seconds: Int, key: String) -> String {
        "Sending in \(seconds) s — pause to send now"
    }
    public static let listeningLabel = "handcuffs, listening"
    /// How much of a partial transcript the bar shows, in Unicode scalars.
    public static let heardShown = 200

    /// The fixed line for a refusal (the brain's or the client's).
    public static func micRefused(_ reason: AppChannelCodec.MicReason) -> String {
        switch reason {
        case .stopped: stopped
        case .busy: busy
        case .privateModeInvalid: privateModeVoiceOff
        case .microphoneDenied: microphoneOff
        case .microphoneNotDetermined: allowMicrophone
        case .sttAssetsNotInstalled, .sttAssetsDownloading, .sttLocaleUnsupported, .sttDeviceUnsupported,
            .noClientVoice:
            speechNotReady
        case .speechFailed, .audioFailed: voiceFailed
        case .sttNotOnDevice: voiceNeedsOnDevice
        case .routingUnavailable: voiceNeedsRouting
        }
    }
}
