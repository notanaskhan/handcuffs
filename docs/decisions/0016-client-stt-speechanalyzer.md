# 0016 — Client speech-to-text: SpeechAnalyzer only, on-device only

**Status:** accepted (F093, 2026-12-17)

**Context.** Plan Q8 puts the default speech-to-text engine in the client, as Apple on-device transcription.
Plan § 12 had planned this ADR as "0006 STT placement", but number 0006 went to secure-field labels. On
2026-12-16 the human raised the floor to macOS 26 (Q12) and said Q8 uses `SpeechAnalyzer` only, with no
`SFSpeechRecognizer` fallback. Toolchain: CLT 27.3 (Swift 6.4.4, macOS 27.3 SDK). Contract:
docs/sprints/F093.md and its Rev 2.

**Decision.**
- **Placement.** The engine runs in the client (`HCAudio`). The brain still routes the STT job (F088) and
  owns the cloud and whisper.cpp adapters (F095). The client sends the existing v1 `transcript` message:
  partials, then exactly one final per utterance, with agent `agt_session` and `audio_end_us` counted from
  the utterance start. No protocol bump.
- **Engines.**
  - `SpeechTranscriber` is used first.
  - `DictationTranscriber` is the on-device fallback. Apple says it uses "the same speech-to-text machine
    learning models as system dictation features do, or as `SFSpeechRecognizer` does when it is
    configured for on-device operation", and it doesn't support network-only locales.
  - Both are `SpeechAnalyzer` modules, and "SpeechAnalyzer transcriber modules don't send audio data of the
    user's voice to Apple's servers".
- **`SFSpeechRecognizer` is banned repo-wide** (guardrail on `SFSpeech*`, `requiresOnDeviceRecognition`,
  `supportsOnDeviceRecognition`, `requestAuthorization`). `requiresOnDeviceRecognition` "only honors this
  setting if `supportsOnDeviceRecognition` is also `true`"; otherwise the recognizer "requires a network".
  One missed check would send the user's voice off the machine.
  - If that path is ever reinstated, the rule is: use it only when `supportsOnDeviceRecognition` is true,
    always set `requiresOnDeviceRecognition = true`, and otherwise refuse with `device_unsupported`.
- **No model downloads.**
  - The client only reads `AssetInventory.status(forModules:)` and uses an engine whose assets are
    `.installed`.
  - It never calls `assetInstallationRequest`, `downloadAndInstall`, `reserve(locale:)` or
    `release(reservedLocale:)` (guardrail). Downloading needs the user's consent, which is a Phase 4 flow.
  - Until then the client reports `assets_not_installed` or `assets_downloading`.
- **Session.**
  - The format comes from `SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith:)`.
  - The analyzer is `SpeechAnalyzer(modules:options: .init(priority: .userInitiated, modelRetention:
    .lingering))`, then `prepareToAnalyze(in:)` and `start(inputSequence:)`.
  - Input is `AnalyzerInput(buffer:bufferStartTime:)`, timed in converted frames.
  - Push-to-talk up calls `finalizeAndFinishThroughEndOfInput()`. Cancel or stop calls
    `cancelAndFinishNow()`.
  - Results are `volatileResults`, with `audioTimeRange` and `transcriptionConfidence`. `fastResults` is
    used only by `hc-stt-check --fast`, until the benchmarks decide.
  - `AnalyzerInputConverter` and `CaptureInputSequenceProvider` are macOS 27+, above the floor. The audio
    path is `AVAudioEngine` input tap → `AVAudioConverter`.
- **Permissions.**
  - Microphone status comes from `AVAudioApplication.shared.recordPermission` (macOS 14+, the same
    framework as the engine). `AVCaptureDevice` is not used.
  - The status is checked before `start`, so the engine's input is never touched without a grant, and
    nothing ever prompts.
  - Speech Recognition authorization is not read: Apple scopes it to `SFSpeechRecognizer`.
- **Privacy.**
  - Audio stays in memory until the analyzer consumes it. Nothing is written to disk.
  - HCAudio never logs. Its statuses and spans carry numbers and fixed text only.
  - Private mode doesn't block listening, because the voice is on-device in every mode. An invalid private
    latch fails closed.

**Docs, checked 2026-12-17** (the 27.3 SDK `Speech.swiftinterface` was also checked):
- https://developer.apple.com/documentation/speech/speechanalyzer
- https://developer.apple.com/documentation/speech/speechtranscriber
- https://developer.apple.com/documentation/speech/dictationtranscriber
- https://developer.apple.com/documentation/speech/speechmoduleresult/resultsfinalizationtime
- https://developer.apple.com/documentation/speech/assetinventory
- https://developer.apple.com/documentation/speech/analyzerinput/init(buffer:bufferstarttime:)
- https://developer.apple.com/documentation/speech/asking-permission-to-use-speech-recognition
- https://developer.apple.com/documentation/speech/sfspeechrecognitionrequest/requiresondevicerecognition
- https://developer.apple.com/documentation/speech/sfspeechrecognizer/supportsondevicerecognition
- https://developer.apple.com/documentation/avfaudio/avaudioengine
- https://developer.apple.com/documentation/avfaudio/avaudioconverter
- https://developer.apple.com/documentation/avfaudio/avaudioapplication/recordpermission-swift.property
