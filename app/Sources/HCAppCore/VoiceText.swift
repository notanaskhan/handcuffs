/// F102: every user-facing string of push-to-talk, in our own wording (ADR 0043). The transcript is shown only
/// through `AppText.sanitise(_:max:)`, after these fixed lines.
extension AppText {
    public static let listening = "Listening…"
    public static let finishing = "Finishing…"
    public static let didNotCatch = "Didn't catch that."
    public static let holdWhileSpeaking = "Keep holding the push-to-talk key while you speak, then let go."
    public static let alreadyListening = "Already listening."
    public static let allowMicrophone = "Allow the microphone, then hold the key again"
    public static let microphoneOff =
        "Microphone access is off for handcuffs. Turn it on in System Settings › Privacy & Security › Microphone."
    public static let voiceNeedsOnDevice = "Voice in the app uses on-device speech only for now."
    public static let voiceNeedsRouting = "Voice needs a routing setup first."
    public static let speechNotReady = "On-device speech isn't ready on this Mac."
    public static let privateModeVoiceOff = "Private mode isn't set up correctly, so voice input is off."
    public static let voiceFailed = "Voice input didn't start. Try again."
    public static let voiceStopped = "Voice stopped: no answer from the session"
    public static let isTaskBarKey = "That key is the task bar shortcut"
    public static let pushToTalkMenu = "Push-to-talk key"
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
