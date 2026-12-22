import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// Test steps 1–3 through the controller over the fakes.
extension HCAudioTests {
    /// Test step 1: partials then one final, with timings.
    @Test func partialsThenFinalWithTimings() async throws {
        let rig = Rig()
        rig.speech.finishTakes = .milliseconds(120)
        rig.speech.finishResults = [
            .fake(
                " to my shopping note", startMs: 900, endMs: 1830, finalizedThroughMs: 1830,
                confidences: [0.95])
        ]
        await rig.listen()
        let session = try #require(rig.session)
        for _ in 0..<4 {
            rig.clock.advance(by: .milliseconds(100))
            rig.audio.deliver(ms: 100)
        }
        session.yield(.fake("add", startMs: 0, endMs: 400))
        await eventually { rig.partials.count == 1 }
        for _ in 0..<5 {
            rig.clock.advance(by: .milliseconds(100))
            rig.audio.deliver(ms: 100)
        }
        session.yield(.fake("add milk", startMs: 0, endMs: 900))
        await eventually { rig.partials.count == 2 }
        session.yield(.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 900, confidences: [0.92]))
        rig.clock.advance(by: .milliseconds(150))
        session.yield(.fake(" to my shopping", startMs: 900, endMs: 1600, finalizedThroughMs: 900))
        await eventually { rig.partials.count == 3 }
        rig.controller.end()
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(120))
        await eventually { rig.finals.count == 1 }

        #expect(rig.partials.map(\.text) == ["add", "add milk", "add milk to my shopping"])
        #expect(rig.partials.map(\.audioEndUs) == [400_000, 900_000, 1_600_000])
        #expect(rig.partials.allSatisfy { !$0.isFinal })
        let final = try #require(rig.finals.first)
        #expect(final.text == "add milk to my shopping note")
        #expect(final.audioEndUs == 1_830_000)
        #expect(final.confidencePct == 92)
        let ids = Set(rig.transcripts.map(\.utteranceId))
        #expect(ids == ["utt_abcdef012345_1"])
        #expect(rig.sent.all.allSatisfy { $0.agent == "agt_session" && $0.type == .transcript })
        // Every message is valid on the wire.
        for message in rig.sent.all {
            let line = try message.encodeCanonical()
            #expect(try HCMessage.decode(line: line) == message)
        }
        // The recognizer got exactly the delivered audio, contiguous.
        #expect(session.fedFrames == 9 * 1600)
        #expect(session.fed.map(\.startFrame) == (0..<9).map { Int64($0 * 1600) })
        #expect(rig.statuses.all.first == .listening)
        #expect(rig.statuses.all.last == .finished)
        let span = try #require(rig.spans.all.first)
        #expect(span.outcome == .finalSent)
        #expect(span.audioUs == 900_000)
        #expect(span.tailUs == 120_000)
        #expect(span.partialsSent == 3)
    }

    @Test func aSecondUtteranceGetsANewID() async throws {
        let rig = Rig()
        await rig.listen()
        rig.controller.end()
        await eventually { rig.finals.count == 1 }
        await rig.listen()
        rig.controller.end()
        await eventually { rig.finals.count == 2 }
        #expect(rig.finals.map(\.utteranceId) == ["utt_abcdef012345_1", "utt_abcdef012345_2"])
        // No speech: an empty final, so the brain can end its warm-up.
        #expect(rig.finals.map(\.text) == ["", ""])
        #expect(rig.log.calls.filter { $0 == "probe" }.count == 1)
    }

    /// Test step 3: a missing microphone permission is a clear status and nothing starts.
    @Test func microphoneDeniedIsAClearRefusal() async {
        let rig = Rig()
        rig.audio.permission = .denied
        #expect(await rig.controller.begin() == .refused(.microphoneDenied))
        #expect(rig.log.calls == ["permission"])
        #expect(rig.sent.all.isEmpty)
        #expect(
            ListenRefusal.microphoneDenied.message
                == "Microphone access is off for handcuffs. Turn it on in System Settings › Privacy & Security › Microphone."
        )
    }

    @Test func microphoneNotDeterminedIsAClearRefusal() async {
        let rig = Rig()
        rig.audio.permission = .notDetermined
        #expect(await rig.controller.begin() == .refused(.microphoneNotDetermined))
        #expect(rig.log.calls == ["permission"])
        #expect(
            ListenRefusal.microphoneNotDetermined.message
                == "Voice input needs Microphone access. handcuffs will ask during setup.")
    }

    @Test func permissionRevokedBeforeStartIsTheSameRefusal() async throws {
        let rig = Rig()
        rig.audio.startError = .permissionDenied
        #expect(await rig.controller.begin() == .refused(.microphoneDenied))
        #expect(rig.log.calls == ["permission", "probe", "startSession", "start", "cancel"])
        #expect(rig.sent.all.isEmpty)
    }

    /// Test step 2: on-device unavailable → a capability refusal, nothing started, nothing sent.
    @Test func unavailableSttRefusesBeforeAnySession() async {
        let rig = Rig()
        rig.speech.probeResult = SpeechProbe(
            transcriberAvailable: true, transcriberLocale: Locale(identifier: "en_US"),
            transcriberAssets: .supported, dictationLocale: nil, dictationAssets: .unsupported)
        #expect(await rig.controller.begin() == .refused(.sttUnavailable(.assetsNotInstalled)))
        #expect(await rig.controller.begin() == .refused(.sttUnavailable(.assetsNotInstalled)))
        // A not-ready probe isn't cached: the second press asks again (assets may have been downloaded since).
        #expect(rig.log.calls == ["permission", "probe", "permission", "probe"])
        #expect(rig.sent.all.isEmpty)
        rig.speech.probeResult.transcriberAssets = .installed
        #expect(await rig.controller.begin() == .listening)
        #expect(rig.speech.engines == [SpeechEngine(kind: .transcriber, locale: Locale(identifier: "en_US"))])
    }

    @Test func sessionStartFailureIsASpeechRefusal() async {
        let rig = Rig()
        rig.speech.startError = .failed(code: 7)
        #expect(await rig.controller.begin() == .refused(.speechFailed(code: 7)))
        #expect(!rig.log.calls.contains("start"))
    }

    @Test func audioStartFailureCancelsTheSession() async {
        let rig = Rig()
        rig.audio.startError = .noInputDevice
        #expect(
            await rig.controller.begin() == .refused(.audioFailed(code: AudioBackendError.noInputDevice.code))
        )
        #expect(rig.log.calls.suffix(2) == ["start", "cancel"])
    }

    @Test func beginWhileListeningIsBusyAndIdleCallsAreNoOps() async {
        let rig = Rig()
        rig.controller.end()
        rig.controller.cancel()
        #expect(rig.log.calls.isEmpty)
        await rig.listen()
        #expect(await rig.controller.begin() == .refused(.busy))
        rig.controller.end()
        rig.controller.end()
        await eventually { rig.finals.count == 1 }
        await settle()
        #expect(rig.finals.count == 1)
        #expect(rig.log.calls.filter { $0 == "finish" }.count == 1)
    }

    @Test func theAnalyzerFormatIsWhatTheMicIsAskedFor() async {
        let rig = Rig()
        rig.speech.format = AudioFormatSpec(sampleRate: 16_000, channels: 1, sample: .float32)
        await rig.listen()
        #expect(
            rig.audio.startedFormats == [AudioFormatSpec(sampleRate: 16_000, channels: 1, sample: .float32)])
    }
}
