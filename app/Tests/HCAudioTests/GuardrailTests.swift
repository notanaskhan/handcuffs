import Foundation
import Testing

/// Static checks over the real tree: no network recognition, Speech and the microphone confined to the real
/// files, no audio to disk or logs, imports, packaging (contract "Static checks", Rev 2).
extension HCAudioTests {
    private static var sourceFiles: [SourceFile] {
        get throws { try SwiftSource.files(under: AudioPaths.allSources) }
    }

    private static func source(_ path: String) throws -> SourceFile {
        try #require(try sourceFiles.first { $0.path == path }, "\(path)")
    }

    @Test func noNetworkRecognitionAndSpeechStaysInTheRealFiles() throws {
        let sources = try Self.sourceFiles
        for path in AudioScan.realFiles.union([AudioScan.toolMain]) {
            #expect(sources.contains { $0.path == path }, "\(path)")
        }
        let sourceHits = AudioScan.sourceHits(sources)
        let testHits = AudioScan.testHits(try SwiftSource.files(under: AudioPaths.allTests))
        #expect(sourceHits.isEmpty, "\(sourceHits)")
        #expect(testHits.isEmpty, "\(testHits)")
    }

    @Test func realFilesUseTheContractedCalls() throws {
        let contracted: [String: [String]] = [
            AudioScan.audioPath: [
                "recordPermission", "outputFormat(forBus:", "AVAudioEngineConfigurationChange",
                "removeTap(onBus:",
                ".noDataNow", ".haveData", "AudioLevel.dbfs(", "int16ChannelData", "floatChannelData",
            ],
            AudioScan.speechPath: [
                "bestAvailableAudioFormat(compatibleWith:", "prepareToAnalyze(in:", "start(inputSequence:",
                "finalizeAndFinishThroughEndOfInput()", "cancelAndFinishNow()", "bufferStartTime:",
                "modelRetention:.lingering", "finalize(through:",
            ],
            AudioScan.probePath: [
                "status(forModules:", ".installed", "isAvailable", "supportedLocale(equivalentTo:",
                ".volatileResults",
            ],
        ]
        for (path, tokens) in contracted {
            let code = SwiftSource.squeezed(try Self.source(path).text, keepStrings: true)
            for token in tokens {
                #expect(code.contains(token), "\(path) is missing \(token)")
            }
        }
        let audio = SwiftSource.squeezed(try Self.source(AudioScan.audioPath).text)
        #expect(!audio.contains(".endOfStream"))
    }

    @Test func importsAreConfined() throws {
        for file in try Self.sourceFiles where file.path.hasPrefix("HCAudio/") {
            let imports = Set(AudioScan.imports(file))
            let allowed: Set<String> =
                switch file.path {
                case AudioScan.audioPath: ["import AVFAudio", "import Foundation"]
                case AudioScan.speechPath, AudioScan.probePath:
                    ["import AVFAudio", "import CoreMedia", "import Foundation", "import Speech"]
                default: ["import Foundation", "import HCProtocol"]
                }
            #expect(imports.isSubset(of: allowed), "\(file.path): \(imports)")
            #expect(!file.text.contains("Fake"), "\(file.path)")
        }
    }

    @Test func packageWiringIsAddedLinesOnly() throws {
        let manifest = try String(
            contentsOf: AudioPaths.app.appendingPathComponent("Package.swift"), encoding: .utf8)
        let lines = manifest.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        #expect(lines.contains(".target(name: \"HCAudio\", dependencies: [\"HCProtocol\"]),"))
        #expect(lines.contains(".executableTarget(name: \"hc-stt-check\", dependencies: [\"HCAudio\"]),"))
        let support = lines.filter { $0.contains("HCAudioTestSupport") }
        #expect(support.count >= 2)
        for line in support where !line.hasPrefix(".target(name: \"HCAudioTestSupport\"") {
            #expect(line.hasPrefix(".testTarget("), "\(line)")
        }
        // F102: the client links HCAudio (push-to-talk); the app targets never do (G-A1).
        let client = try #require(lines.first { $0.hasPrefix(".target(name: \"HCClient\"") })
        #expect(client.contains("\"HCAudio\""))
        for app in ["HCAppCore", "HCAppUI", "HCMenuBar"] {
            let line = try #require(lines.first { $0.contains("name: \"\(app)\"") && $0.hasPrefix(".") })
            #expect(!line.contains("HCAudio"), "\(app)")
        }
        for file in try Self.sourceFiles where !file.path.hasPrefix("HCAudioTestSupport/") {
            #expect(!file.text.contains("HCAudioTestSupport"), "\(file.path)")
        }
    }
}
