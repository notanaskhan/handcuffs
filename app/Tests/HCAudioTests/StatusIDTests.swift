import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// F102 (contract Rev 2 R5, Rev 3 S1/S6): `begin(id:)` takes the app-minted utterance id; every status carries
/// it (`onStatus(id, status)`): refusals the id `begin` was given, asynchronous statuses `utterance.id`. A
/// malformed id is its own refusal, `.badID`, and nothing starts. The transcript carries the same id.
extension HCAudioTests {
    static let appID = "utt_K3m9Q2x7Z1b5N8c4V6d0"
    static let otherID = "utt_Z9y8X7w6V5u4T3s2R1q0"

    @Test func beginWithAnIDTagsEveryStatusAndTheTranscript() async throws {
        let rig = Rig()
        rig.speech.finishResults = [.fake("click Increment", startMs: 0, endMs: 900, finalizedThroughMs: 900)]
        #expect(await rig.controller.begin(id: Self.appID) == .listening)
        let session = try #require(rig.session)
        rig.audio.deliver(ms: 100)
        session.yield(.fake("click", startMs: 0, endMs: 400))
        await eventually { rig.partials.count == 1 }
        rig.controller.end()
        await eventually { rig.finals.count == 1 }
        await eventually { rig.tagged.all.contains { $0.1 == .finished } }
        #expect(rig.tagged.all.map(\.0).allSatisfy { $0 == Self.appID })
        #expect(rig.tagged.all.map(\.1) == [.listening, .finishing, .finished])
        #expect(rig.transcripts.map(\.utteranceId).allSatisfy { $0 == Self.appID })
    }

    @Test func plainBeginStillMintsItsOwnID() async {
        let rig = Rig()
        await rig.listen()
        #expect(rig.tagged.all.first?.0 == "utt_abcdef012345_1")
    }

    @Test func aMalformedIDIsItsOwnRefusalAndNothingStarts() async {  // S6
        let rig = Rig()
        for bad in ["bad", "utt_", "utt_a b", "utt_" + String(repeating: "a", count: 65), Self.appID + "\n"] {
            #expect(await rig.controller.begin(id: bad) == .refused(.badID))
        }
        #expect(rig.log.calls.isEmpty)  // not even the permission read
        #expect(rig.tagged.all.count == 5 && rig.tagged.all.allSatisfy { $0.1 == .refused(.badID) })
        #expect(rig.controller.isIdle)
        #expect(!ListenRefusal.badID.message.isEmpty)
    }

    @Test func everyRefusalCarriesTheRequestedID() async {  // R4 / S1, mutant 22
        let unsupported = SpeechProbe(
            transcriberAvailable: true, transcriberLocale: Locale(identifier: "en_US"),
            transcriberAssets: .supported, dictationLocale: nil, dictationAssets: .unsupported)
        let cases: [(String, (Rig) -> Void, ListenRefusal)] = [
            ("latch", { $0.latch.set() }, .stopped),
            ("private", { $0.privacy = .invalid }, .privateModeInvalid),
            ("denied", { $0.audio.permission = .denied }, .microphoneDenied),
            ("undetermined", { $0.audio.permission = .notDetermined }, .microphoneNotDetermined),
            ("assets", { $0.speech.probeResult = unsupported }, .sttUnavailable(.assetsNotInstalled)),
            ("session", { $0.speech.startError = .failed(code: 7) }, .speechFailed(code: 7)),
            ("revoked", { $0.audio.startError = .permissionDenied }, .microphoneDenied),
            (
                "engine", { $0.audio.startError = .failed(code: 9) },
                .audioFailed(code: AudioBackendError.failed(code: 9).code)
            ),
        ]
        for (name, setup, refusal) in cases {
            let rig = Rig()
            setup(rig)
            let status = await rig.controller.begin(id: Self.appID)
            #expect(status == .refused(refusal), "\(name)")
            #expect(rig.tagged.all.map(\.0) == [Self.appID], "\(name)")
            #expect(rig.tagged.all.map(\.1) == [.refused(refusal)], "\(name)")
        }
    }

    @Test func busyIsReportedUnderTheSecondID() async {
        let rig = Rig()
        #expect(await rig.controller.begin(id: Self.appID) == .listening)
        #expect(await rig.controller.begin(id: Self.otherID) == .refused(.busy))
        #expect(rig.tagged.all.last?.0 == Self.otherID)
        #expect(rig.tagged.all.last?.1 == .refused(.busy))
    }

    @Test func asyncStatusesCarryTheUtterancesID() async {  // S1: max_duration, then the final
        let rig = Rig()
        #expect(await rig.controller.begin(id: Self.appID) == .listening)
        rig.clock.advance(by: .milliseconds(32_000))
        rig.controller.tick()
        await eventually { rig.finals.count == 1 }
        await eventually { rig.tagged.all.contains { $0.1 == .finished } }
        #expect(rig.tagged.all.allSatisfy { $0.0 == Self.appID })
        #expect(rig.tagged.all.map(\.1) == [.listening, .maxDuration, .finished])
    }

    /// R4: the silent path, reported by VoiceWiring.
    @Test func aQuickTapWhileStartingReturnsCancelled() async {
        let rig = Rig()
        rig.speech.startTakes = .milliseconds(50)
        let begin = Task { await rig.controller.begin(id: Self.appID) }
        await eventually { rig.clock.sleeping == 1 }
        rig.controller.end()
        rig.clock.advance(by: .milliseconds(50))
        #expect(await begin.value == .cancelled)
        #expect(!rig.audio.isRunning)
        #expect(rig.controller.isIdle)
    }
}
