import Foundation
import Testing

/// F102 guardrails G-V1…G-V3 and the extended G-T1/G-T3/G-T6 (contract § 5.3, Rev 2 R18), source scans with
/// planted meta tests. Fix-its: G-V1 "submit through TaskBarModel.submit(text:), ADR 0043"; G-V2 "a transcript
/// only ever becomes task text, never an answer, arm or consent"; G-V3 "the app never captures audio; the one
/// microphone request lives in HCMenuBar/MicAccess.swift".
@Suite struct VoiceGuardrailTests {
    static let appTargets = ["HCAppCore", "HCAppUI", "HCMenuBar"]
    static let voiceFiles: Set<String> = [
        "HCAppCore/PTTModel.swift", "HCAppCore/PTTWatchdog.swift", "HCAppCore/PushToTalk.swift",
        "HCAppCore/MicIndicator.swift", "HCAppCore/HotkeyDispatch.swift", "HCAppCore/AppChannelVoice.swift",
        "HCAppCore/VoiceText.swift", "HCMenuBar/PTTWiring.swift", "HCMenuBar/MicAccess.swift",
    ]

    static func voice() throws -> [AppSources.File] {
        let files = try AppSources.files(in: appTargets).filter { voiceFiles.contains($0.path) }
        #expect(files.count == voiceFiles.count)
        return files
    }

    // --- G-V1: one task builder ---------------------------------------------------------------------------

    static func taskSites(_ code: String) -> Int { code.components(separatedBy: ".task(id:").count - 1 }

    @Test func gV1OneTaskConstructionSite() throws {
        let core = try AppSources.files(in: ["HCAppCore"])
        let sites = core.map { ($0.path, Self.taskSites($0.code)) }.filter { $0.1 > 0 }
        #expect(sites.map(\.0) == ["HCAppCore/TaskBarModel.swift"] && sites.first?.1 == 1, "\(sites)")
        for target in ["HCAppUI", "HCMenuBar"] {
            for file in try AppSources.files(in: [target]) {
                #expect(Self.taskSites(file.code) == 0, "\(file.path)")
            }
        }
        #expect(Self.taskSites("x(.task(id: a, text: b, app: c)); y(.task(id: d, text: e, app: f))") == 2)
    }

    // --- G-V2: a transcript only becomes task text ----------------------------------------------------------

    static let answerWords = ["confirm", "approve", "consent", "arm(", "armed", "setLive", "LiveArming"]

    @Test func gV2HeardOnlyFeedsTheSubmit() throws {
        for file in try Self.voice() {
            for word in Self.answerWords { #expect(!file.code.contains(word), "\(file.path) names \(word)") }
        }
        let all = try AppSources.files(in: Self.appTargets)
        let heardUsers = all.filter { $0.code.contains("case .heard") }.map(\.path).sorted()
        #expect(heardUsers == ["HCAppCore/PTTReports.swift"], "\(heardUsers)")  // split from PTTModel.swift
        let ptt = try #require(all.first { $0.path == "HCAppCore/PTTReports.swift" })
        #expect(ptt.code.contains("submitVoice("))
    }

    // --- G-V3: the app never captures audio ----------------------------------------------------------------

    static let capture = [
        "AVAudioEngine", "installTap", "inputNode", "AVCaptureDevice", "requestAccess", "SpeechAnalyzer",
        "import Speech", "SFSpeech", "AVAudioRecorder", "AVAudioFile",
    ]

    static func captureHits(_ code: String) -> [String] { capture.filter { code.contains($0) } }

    /// ADR 0065: the app's one Speech file reads and installs Apple's model assets after a menu click; it may
    /// import Speech, nothing else of the capture list.
    static let speechAssetsPath = "HCMenuBar/SpeechAssets.swift"

    @Test func gV3NoCaptureAndOneMicRequest() throws {
        let all = try AppSources.files(in: Self.appTargets)
        for file in all {
            let hits = Self.captureHits(file.code).filter {
                !(file.path == Self.speechAssetsPath && $0 == "import Speech")
            }
            #expect(hits.isEmpty, "\(file.path)")
        }
        let speech = all.filter { $0.code.contains("import Speech") }.map(\.path)
        #expect(speech == [Self.speechAssetsPath], "\(speech)")
        let avf = all.filter {
            $0.code.contains("import AVFAudio") || $0.code.contains("import AVFoundation")
        }
        // v0.2 spoken answers: AnswerSpeaker only speaks (AVSpeechSynthesizer); the capture list above still
        // holds for it like every file.
        #expect(avf.map(\.path).sorted() == ["HCMenuBar/AnswerSpeaker.swift", "HCMenuBar/MicAccess.swift"])
        let requests = all.map { $0.code.components(separatedBy: "requestRecordPermission").count - 1 }
        #expect(requests.reduce(0, +) == 1)
        #expect(Self.captureHits("engine.inputNode.installTap(onBus: 0)") == ["installTap", "inputNode"])
    }

    // --- G-T1 / G-T6 over the new files --------------------------------------------------------------------

    @Test func noLiveSymbolsAndNoLoggingInTheVoiceFiles() throws {
        let logging = ["print(", "NSLog", "os_log", "Logger(", "FileHandle.standardError"]
        for file in try Self.voice() {
            #expect(TaskBarGuardrailTests.liveHits(file.code).isEmpty, "\(file.path)")
            for name in logging { #expect(!file.code.contains(name), "\(file.path) names \(name)") }
            for name in TaskBarGuardrailTests.persistence {
                #expect(!file.code.contains(name), "\(file.path) names \(name)")
            }
        }
    }

    @Test func theInfoPlistExplainsTheMicrophone() throws {
        let plist = AppSources.root.appendingPathComponent("../Support/HCMenuBar-Info.plist")
            .standardizedFileURL
        let text = try String(contentsOf: plist, encoding: .utf8)
        #expect(text.contains("<key>NSMicrophoneUsageDescription</key>"))
        #expect(text.contains("handcuffs listens only while you hold the push-to-talk key."))
    }
}
