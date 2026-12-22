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

    /// Security review MEDIUM: more ways to log or write, in HCAudio and the tool.
    @Test func plantedWritesAndSideChannelsInAudioCodeAreCaught() {
        let planted = [
            ("debugPrint(", "debugPrint(text)"), ("dump(", "dump(result)"),
            ("write(toFile:", "try text.write(toFile: path, atomically: true, encoding: .utf8)"),
            ("contentsOf:", "let d = try Data(contentsOf: url)"),
            ("UserDefaults", "UserDefaults.standard.set(text, forKey: k)"),
            ("NSPasteboard", "NSPasteboard.general.setString(text, forType: .string)"),
            ("open(", "let fd = open(path, O_WRONLY)"), ("fwrite", "fwrite(p, 1, n, f)"),
            ("FileHandle", "FileHandle.standardError.write(d)"),
        ]
        for (token, code) in planted {
            for path in ["HCAudio/ListenFlow.swift", AudioScan.toolMain] {
                #expect(Self.hits(code, path: path).contains("\(path): \(token)"), "\(path) \(token)")
            }
            #expect(!Self.hits(code, path: "HCClient/A.swift").contains("HCClient/A.swift: \(token)"))
        }
    }

    /// Security re-check LOW: system log, preferences, iCloud, archiving, distributed notifications and a
    /// raw write(2), in HCAudio and the tool.
    @Test func plantedLogsPersistenceAndRawWritesAreCaught() {
        let planted = [
            ("syslog(", "syslog(LOG_ERR, text)"),
            ("CFPreferences", "CFPreferencesSetAppValue(key, value, app)"),
            ("NSUbiquitousKeyValueStore", "NSUbiquitousKeyValueStore.default.set(text, forKey: k)"),
            (
                "NSKeyedArchiver",
                "let d = try NSKeyedArchiver.archivedData(withRootObject: x, requiringSecureCoding: true)"
            ),
            (
                "DistributedNotificationCenter",
                "DistributedNotificationCenter.default().postNotificationName(n, object: text)"
            ),
            ("Darwin.write(", "_ = Darwin.write(2, p, n)"),
            ("write(", "_ = write(2, p, n)"),
            ("write(", "f(write(1, p, n))"),
        ]
        for (token, code) in planted {
            for path in ["HCAudio/ListenFlow.swift", AudioScan.toolMain] {
                #expect(Self.hits(code, path: path).contains("\(path): \(token)"), "\(path) \(code)")
            }
            #expect(!Self.hits(code, path: "HCClient/A.swift").contains("HCClient/A.swift: \(token)"))
        }
        // A method named write on some value, or another identifier ending in write, is not a raw write(2).
        #expect(
            !Self.hits("buffer.write(d)", path: "HCAudio/ListenFlow.swift").contains(
                "HCAudio/ListenFlow.swift: write("))
        #expect(
            !Self.hits("rewrite(x)", path: "HCAudio/ListenFlow.swift").contains(
                "HCAudio/ListenFlow.swift: write("))
    }

    /// F094: the VAD module is banned everywhere, the real speech file included.
    @Test func plantedVoiceActivityModuleIsCaught() {
        let module = "Speech" + "Detector"
        #expect(
            Self.hits("let d = \(module)()", path: AudioScan.speechPath)
                == ["\(AudioScan.speechPath): \(module)"])
        #expect(Self.hits("let d = \(module)()") == ["HCClient/A.swift: \(module)"])
    }

    /// F094 Rev 2 item 4: levels and the detector stay out of the tool and the message builder.
    @Test func plantedLevelLeaksAreCaught() {
        #expect(
            Self.hits("print(chunk.level)", path: AudioScan.toolMain) == ["\(AudioScan.toolMain): .level"])
        #expect(
            Self.hits("let d = PauseDetector(config: c)", path: "hc-stt-check/Summary.swift")
                == ["hc-stt-check/Summary.swift: PauseDetector"])
        #expect(
            Self.hits("text += String(chunk.level)", path: "HCAudio/ListenFlow.swift")
                == ["HCAudio/ListenFlow.swift: .level"])
        #expect(Self.hits("let l = chunk.level", path: "HCAudio/ListenEndpoint.swift").isEmpty)
    }
}
