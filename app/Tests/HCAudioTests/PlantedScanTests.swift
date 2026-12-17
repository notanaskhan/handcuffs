import Foundation
import Testing

/// Planted bypasses the F093 guardrail must catch (contract "Static checks").
extension HCAudioTests {
    private static func hits(_ text: String, path: String = "HCClient/A.swift") -> [String] {
        AudioScan.sourceHits([SourceFile(path: path, text: text)])
    }

    @Test func plantedNetworkRecognizerIsCaughtEverywhere() {
        #expect(Self.hits("let r = SFSpeechRecognizer()") == ["HCClient/A.swift: SFSpeech"])
        #expect(Self.hits("let name = \"SFSpeechRecognizer\"") == ["HCClient/A.swift: SFSpeech"])
        #expect(
            Self.hits("request.requiresOnDeviceRecognition = true", path: AudioScan.speechPath)
                == ["\(AudioScan.speechPath): requiresOnDeviceRecognition"])
        #expect(
            Self.hits("try await request.downloadAndInstall()", path: AudioScan.probePath)
                == ["\(AudioScan.probePath): downloadAndInstall"])
        // A comment is not code.
        #expect(Self.hits("/* SFSpeechRecognizer */ let x = 1").isEmpty)
    }

    @Test func plantedAudioToDiskAndPromptsAreCaught() {
        #expect(
            Self.hits("let f = try AVAudioFile(forWriting: url, settings: [:])", path: AudioScan.audioPath)
                == ["\(AudioScan.audioPath): AVAudioFile"])
        #expect(
            Self.hits("AVAudioApplication.requestRecordPermission { _ in }", path: AudioScan.toolMain)
                == [
                    "\(AudioScan.toolMain): requestRecordPermission", "\(AudioScan.toolMain): AVAudio",
                    "\(AudioScan.toolMain): AVAudioApplication",
                ])
    }

    @Test func plantedLoggingAndNetworkInAudioCodeAreCaught() {
        #expect(
            Self.hits("print(text)", path: "HCAudio/TranscriptAssembler.swift")
                == ["HCAudio/TranscriptAssembler.swift: print("])
        #expect(Self.hits("print(text)", path: AudioScan.toolMain).isEmpty)
        #expect(
            Self.hits("let s = URLSession.shared", path: "HCAudio/ListenController.swift")
                == ["HCAudio/ListenController.swift: URLSession"])
    }

    @Test func plantedSpeechOrMicOutsideTheRealFilesIsCaught() {
        #expect(
            Self.hits("let a = SpeechAnalyzer(modules: [])", path: "HCAudio/ListenController.swift")
                == ["HCAudio/ListenController.swift: SpeechAnalyzer"])
        #expect(
            Self.hits("let e = AVAudioEngine()", path: AudioScan.speechPath)
                == ["\(AudioScan.speechPath): AVAudioEngine"])
        #expect(
            Self.hits("let e = AVAudioEngine()", path: "HCClient/Nested/Deep/B.swift")
                == ["HCClient/Nested/Deep/B.swift: AVAudio", "HCClient/Nested/Deep/B.swift: AVAudioEngine"])
        #expect(Self.hits("let e = AVAudioEngine()", path: AudioScan.audioPath).isEmpty)
    }

    @Test func plantedRealBackendNamesOutsideTheirFilesAreCaught() {
        let name = "Real" + "AudioBackend"
        #expect(Self.hits("let b = \(name)()") == ["HCClient/A.swift: \(name)"])
        #expect(Self.hits("let b = \(name)()", path: AudioScan.toolMain).isEmpty)
    }
}
