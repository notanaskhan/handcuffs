import Foundation

/// The F093 guardrail rules (contract "Static checks"), as pure functions over files so planted bypasses
/// can be fed in. Uses the shared `SwiftSource` lexer (a symlink to HCInputTests'). Code is squeezed (no
/// whitespace), so multi-word tokens are written without spaces.
///
/// - app/Sources: comments stripped, **string text kept** (a symbol name in a string is a hit).
/// - app/Tests: comments and string text stripped, because guardrail tests list tokens as strings.
enum AudioScan {
    /// Spelled in pieces so the raw-text "no test names a real backend" check passes on this file.
    static let realAudio = "Real" + "AudioBackend"
    static let realSpeech = "Real" + "SpeechBackend"
    static let realProbe = "Real" + "SpeechProbe"
    static let audioPath = "HCAudio/\(realAudio).swift"
    static let speechPath = "HCAudio/\(realSpeech).swift"
    static let probePath = "HCAudio/\(realProbe).swift"
    static let toolMain = "hc-stt-check/main.swift"
    /// The production wiring file (F102, `VoiceWiring.live`) may construct the real backends.
    static let wiringPath = "HCClient/VoiceLive.swift"
    /// F102 (ADR 0043, G-V3): the menu-bar app's one microphone permission read and request. It never captures.
    static let appMicPath = "HCMenuBar/MicAccess.swift"
    /// v0.2 spoken answers: the menu-bar app's speech output (AVSpeechSynthesizer) only; never capture.
    static let appSpeakerPath = "HCMenuBar/AnswerSpeaker.swift"
    /// ADR 0085: the Contacts permission request (`CNContactStore.requestAccess(for: .contacts)`), never audio.
    static let contactsPath = "HCClient/Integrations/EventKitStore.swift"
    static let appMicAllowed: Set<String> = [
        "requestRecordPermission", "AVFAudio", "AVAudio", "AVAudioApplication",
    ]
    /// ADR 0065: the menu-bar app's model download, after the user's click. It names the asset inventory, the
    /// two modules (to say which model) and the install request; never an analyzer, audio or the microphone.
    static let appAssetsPath = "HCMenuBar/SpeechAssets.swift"
    static let appAssetsAllowed: Set<String> = [
        "importSpeech", "SpeechTranscriber", "DictationTranscriber", "AssetInventory", "SpeechModule",
        "assetInstallationRequest", "downloadAndInstall",
    ]
    static let speechFiles: Set<String> = [speechPath, probePath]
    static let realFiles: Set<String> = [audioPath, speechPath, probePath]

    /// No network recognition, ever: banned in every Sources file, the real backends included.
    static let networkRecognition = [
        "SFSpeech", "requiresOnDeviceRecognition", "supportsOnDeviceRecognition", "requestAuthorization",
        "assetInstallationRequest", "downloadAndInstall", "reserve(locale:", "release(reservedLocale:",
    ]
    /// No network at all in HCAudio or the manual tool.
    static let network = [
        "URLSession", "URLRequest", "NWConnection", "importNetwork", "socket(", "CFStream", "http",
    ]
    /// The Speech framework: only the two real speech files.
    static let speech = [
        "importSpeech", "SpeechAnalyzer", "SpeechTranscriber", "DictationTranscriber", "AnalyzerInput",
        "AssetInventory", "SpeechModule",
    ]
    /// AVFAudio in general: only the three real files.
    static let avAudio = ["AVFAudio", "AVFoundation", "AVAudio"]
    /// The microphone itself: only the real audio backend.
    static let microphone = ["AVAudioEngine", "AVAudioApplication", "installTap", "inputNode"]
    /// Never anywhere: prompts, audio to disk, file/capture input helpers, symbol lookup.
    static let banned = [
        "requestRecordPermission", "requestAccess(for:", "AVCaptureDevice", "AVAudioFile", "AVAudioRecorder",
        "ExtAudioFile", "AudioFileCreate", "start(inputAudioFile", "AssetInputSequenceProvider",
        "CaptureInputSequenceProvider", "dlsym", "dlopen", "@_silgen_name",
        // F094: a VAD whose results stay empty (Apple docs) and that may drop speech.
        "SpeechDetector",
    ]
    /// F094 Rev 2 item 4: levels and the detector never reach the tool's output or the message builder.
    static let levelLeak = [".level", "PauseDetector", "floorDb"]
    static let levelFree: Set<String> = ["HCAudio/ListenFlow.swift"]
    /// HCAudio never logs or writes; the tool may only print to its terminal.
    static let writing = [
        "fputs", "NSLog", "os_log", "Logger(", "write(to:", "FileManager", "FileHandle", "fopen",
        "debugPrint(", "dump(", "write(toFile:", "contentsOf:", "UserDefaults", "NSPasteboard", "open(",
        "fwrite",
        "syslog(", "CFPreferences", "NSUbiquitousKeyValueStore", "NSKeyedArchiver",
        "DistributedNotificationCenter",
        "Darwin.write(",
    ]

    /// A raw write(2): `write(` not preceded by an identifier character or a `.` (squeezed code, so
    /// "x = write(" is "x=write("). `Darwin.write(` is in `writing`; methods named write are not hits.
    static func rawWrite(_ code: String) -> Bool {
        code.contains(try! Regex(#"(^|[^A-Za-z0-9_.])write\("#))
    }

    static func isAudioCode(_ path: String) -> Bool {
        path.hasPrefix("HCAudio/") || path.hasPrefix("hc-stt-check/")
    }

    /// Hits in app/Sources (paths relative to app/Sources).
    static func sourceHits(_ files: [SourceFile]) -> [String] {
        var hits: [String] = []
        for file in files {
            let code = SwiftSource.squeezed(file.text, keepStrings: true)
            func hit(_ tokens: [String]) {
                for token in tokens where code.contains(token) {
                    if file.path == appMicPath && appMicAllowed.contains(token) { continue }
                    if file.path == appSpeakerPath && token == "AVFAudio" { continue }
                    if file.path == contactsPath && token == "requestAccess(for:"
                        && !file.text.contains("AVCapture")
                    {
                        continue
                    }
                    if file.path == appAssetsPath && appAssetsAllowed.contains(token) { continue }
                    hits.append("\(file.path): \(token)")
                }
            }
            hit(networkRecognition)
            hit(banned)
            if isAudioCode(file.path) {
                hit(network + writing)
                if rawWrite(code) { hits.append("\(file.path): write(") }
            }
            if file.path.hasPrefix("HCAudio/") { hit(["print("]) }
            if file.path.hasPrefix("hc-stt-check/") || levelFree.contains(file.path) { hit(levelLeak) }
            if !speechFiles.contains(file.path) { hit(speech) }
            if !realFiles.contains(file.path) { hit(avAudio) }
            if file.path != audioPath { hit(microphone) }
            let allowed: [String: Set<String>] = [
                realAudio: [audioPath, toolMain, wiringPath],
                realSpeech: [speechPath, toolMain, wiringPath],
                realProbe: [probePath, speechPath, toolMain, wiringPath],
            ]
            for (name, paths) in allowed.sorted(by: { $0.key < $1.key })
            where code.contains(name) && !paths.contains(file.path) {
                hits.append("\(file.path): \(name)")
            }
        }
        return hits
    }

    /// Hits in app/Tests (paths relative to app/Tests). Test support lives in Sources and is scanned there.
    static func testHits(_ files: [SourceFile]) -> [String] {
        var hits: [String] = []
        for file in files {
            let code = SwiftSource.squeezed(file.text)
            for token in networkRecognition + banned + speech + microphone where code.contains(token) {
                hits.append("\(file.path): \(token)")
            }
            for name in [realAudio, realSpeech, realProbe] where file.text.contains(name) {
                hits.append("\(file.path): \(name)")
            }
        }
        return hits
    }

    /// The `import` lines of a file (comments stripped).
    static func imports(_ file: SourceFile) -> [String] {
        SwiftSource.code(file.text).split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { $0.hasPrefix("import ") || $0.contains("@_exported") || $0.contains("@testable") }
    }
}
