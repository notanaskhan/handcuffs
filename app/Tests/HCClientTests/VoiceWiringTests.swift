import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import HCStop
import Testing

@testable import HCClient

/// F102 (contract § 3.1, Rev 2 R4/R6/R14/R15, Rev 3 S1/S5/S6/S8): the client's push-to-talk wiring.
/// `listen{start|end|cancel}` drive the one ListenController; every status goes out as one `listen_status`
/// with the app-minted id (one terminal per id; `max_duration` isn't one); the hello never waits for the speech
/// probe; the transcript never reaches the event log, stderr or any file.
@Suite struct VoiceWiringTests {
    static let utt = "utt_K3m9Q2x7Z1b5N8c4V6d0"
    static let utt2 = "utt_Z9y8X7w6V5u4T3s2R1q0"

    final class Sent: @unchecked Sendable {
        private let lock = NSLock()
        private var items: [HCMessage] = []
        var all: [HCMessage] { lock.withLock { items } }
        func add(_ m: HCMessage) -> Bool {
            lock.withLock { items.append(m) }
            return true
        }
        var statuses: [(String, ListenState, ListenRefusalReason?)] {
            all.compactMap {
                if case .listenStatus(let b) = $0.body { return (b.utteranceId, b.state, b.reason) }
                return nil
            }
        }
        var transcripts: [TranscriptBody] {
            all.compactMap {
                if case .transcript(let b) = $0.body { return b }
                return nil
            }
        }
    }

    final class Latch: @unchecked Sendable {
        private let lock = NSLock()
        private var set = false
        var isSet: Bool { lock.withLock { set } }
        func trigger() { lock.withLock { set = true } }
    }

    struct Rig {
        let log = HCAudioTestSupport.CallLog()
        let clock = ManualAudioClock()
        let audio: FakeAudioBackend
        let speech: FakeSpeechBackend
        let sent = Sent()
        let latch = Latch()
        let wiring: VoiceWiring<ManualAudioClock>

        init(
            privacy: ListenPrivacy = .off, setup: (FakeAudioBackend, FakeSpeechBackend) -> Void = { _, _ in }
        ) {
            audio = FakeAudioBackend(log: log)
            speech = FakeSpeechBackend(log: log, clock: clock)
            setup(audio, speech)
            let sent = sent
            let latch = latch
            wiring = VoiceWiring(
                audio: audio, speech: speech, clock: clock, privacy: privacy, isStopped: { latch.isSet },
                uptimeNs: { 1 }, send: { sent.add($0) })
        }

        func listen(_ op: ListenOp, _ id: String = VoiceWiringTests.utt) {
            wiring.handle(HCMessage.listen(tsNs: 1, utteranceId: id, op: op))
        }
    }

    static func until(_ what: String = "", _ condition: () -> Bool) async {
        for _ in 0..<2000 {
            if condition() { return }
            try? await Task.sleep(for: .milliseconds(1))
        }
        Issue.record("never happened: \(what)")
    }

    @Test func startEndGiveListeningFinishingFinalFinishedUnderTheAppsID() async throws {  // step 1
        let rig = Rig { _, speech in
            speech.finishResults = [.fake("click Increment", startMs: 0, endMs: 900, finalizedThroughMs: 900)]
        }
        rig.listen(.start)
        await Self.until("listening") { rig.audio.isRunning }
        #expect(rig.log.calls.filter { $0 == "start" }.count == 1)
        rig.listen(.end)
        await Self.until("finished") { rig.sent.statuses.contains { $0.1 == .finished } }
        #expect(!rig.audio.isRunning)
        #expect(rig.sent.statuses.map(\.1) == [.listening, .finishing, .finished])
        #expect(rig.sent.statuses.allSatisfy { $0.0 == Self.utt && $0.2 == nil })
        #expect(rig.sent.transcripts.map(\.utteranceId) == [Self.utt])
        #expect(rig.sent.transcripts.first?.text == "click Increment")
        // The final goes out before `finished` (the app submits on the final, Rev 3 S2).
        let kinds = rig.sent.all.map(\.type)
        #expect(kinds.lastIndex(of: .transcript)! < kinds.lastIndex(of: .listenStatus)!)
        #expect(rig.sent.all.allSatisfy { $0.agent == HCMessage.sessionAgent })
    }

    @Test func cancelStopsTheMicAndSendsNoFinal() async {
        let rig = Rig()
        rig.listen(.start)
        await Self.until { rig.audio.isRunning }
        rig.listen(.cancel)
        await Self.until { rig.sent.statuses.contains { $0.1 == .cancelled } }
        #expect(!rig.audio.isRunning && rig.sent.transcripts.isEmpty)
    }

    @Test func endOrCancelForAnotherIDDoesNothing() async {
        let rig = Rig()
        rig.listen(.start)
        await Self.until { rig.audio.isRunning }
        rig.listen(.end, Self.utt2)
        rig.listen(.cancel, Self.utt2)
        try? await Task.sleep(for: .milliseconds(20))
        #expect(rig.audio.isRunning)
        #expect(rig.sent.statuses.map(\.1) == [.listening])
    }

    @Test func theStopLatchClosesTheMicAndNothingMoreIsSent() async {  // V4
        let rig = Rig()
        rig.listen(.start)
        await Self.until { rig.audio.isRunning }
        rig.latch.trigger()
        rig.wiring.stopNow()
        await Self.until { !rig.audio.isRunning }
        let before = rig.sent.all.count
        rig.speech.session?.yield(.fake("late", startMs: 0, endMs: 100))
        try? await Task.sleep(for: .milliseconds(20))
        #expect(rig.sent.transcripts.isEmpty)
        #expect(rig.sent.all.count == before)
        #expect(rig.sent.statuses.last?.1 == .stopped)
    }

    @Test func refusalsAreOneTerminalStatusUnderTheRequestedID() async {  // R4, mutant 22
        let cases: [(String, (FakeAudioBackend, FakeSpeechBackend) -> Void, ListenRefusalReason)] = [
            ("denied", { a, _ in a.permission = .denied }, .microphoneDenied),
            ("undetermined", { a, _ in a.permission = .notDetermined }, .microphoneNotDetermined),
            ("session", { _, s in s.startError = .failed(code: 3) }, .speechFailed),
            ("engine", { a, _ in a.startError = .failed(code: 4) }, .audioFailed),
            (
                "assets",
                { _, s in
                    s.probeResult = SpeechProbe(
                        transcriberAvailable: true, transcriberLocale: Locale(identifier: "en_US"),
                        transcriberAssets: .downloading, dictationLocale: nil, dictationAssets: .unsupported)
                }, .sttAssetsDownloading
            ),
        ]
        for (name, setup, reason) in cases {
            let rig = Rig(setup: setup)
            rig.listen(.start)
            await Self.until(name) { !rig.sent.statuses.isEmpty }
            try? await Task.sleep(for: .milliseconds(10))
            #expect(rig.sent.statuses.count == 1, "\(name)")
            #expect(rig.sent.statuses.first?.0 == Self.utt, "\(name)")
            #expect(rig.sent.statuses.first?.1 == .refused && rig.sent.statuses.first?.2 == reason, "\(name)")
        }
        let latched = Rig()
        latched.latch.trigger()
        latched.listen(.start)
        await Self.until { !latched.sent.statuses.isEmpty }
        #expect(latched.sent.statuses.map(\.2) == [.stopped])
        let privateRig = Rig(privacy: .invalid)
        privateRig.listen(.start)
        await Self.until { !privateRig.sent.statuses.isEmpty }
        #expect(privateRig.sent.statuses.map(\.2) == [.privateModeInvalid])
    }

    @Test func aSecondStartIsBusyUnderItsOwnID() async {
        let rig = Rig()
        rig.listen(.start)
        await Self.until { rig.audio.isRunning }
        rig.listen(.start, Self.utt2)
        await Self.until { rig.sent.statuses.count == 2 }
        #expect(rig.sent.statuses.last.map { [$0.0] } == [Self.utt2])
        #expect(rig.sent.statuses.last?.2 == .busy)
    }

    @Test func aQuickTapWhileStartingIsOneCancelledStatus() async {  // R4 silent path, mutant 23
        let rig = Rig { _, speech in speech.startTakes = .milliseconds(50) }
        rig.listen(.start)
        await Self.until { rig.clock.sleeping == 1 }  // begin is inside the controller, starting
        rig.listen(.end)
        rig.clock.advance(by: .milliseconds(50))
        await Self.until { !rig.sent.statuses.isEmpty }
        try? await Task.sleep(for: .milliseconds(10))
        #expect(rig.sent.statuses.map(\.1) == [.cancelled])
        #expect(rig.sent.statuses.first?.0 == Self.utt)
        #expect(!rig.audio.isRunning)
    }

    /// Evaluator item 2: `end` right after `start`, with no await between, so it can arrive before `begin`
    /// reaches the controller. The mic must never be left running; one terminal per id.
    @Test func startThenEndWithNoAwaitNeverLeavesTheMicOpen() async {
        for _ in 0..<30 {
            let rig = Rig()
            rig.listen(.start)
            rig.listen(.end)
            await Self.until("terminal") { rig.sent.statuses.contains { $0.1.isTerminal } }
            try? await Task.sleep(for: .milliseconds(5))
            #expect(!rig.audio.isRunning)
            #expect(rig.sent.statuses.filter { $0.1.isTerminal }.count == 1)
            #expect(rig.sent.statuses.allSatisfy { $0.0 == Self.utt })
        }
    }

    /// Cancel wins: nothing is sent but the statuses, never a transcript.
    @Test func startThenCancelWithNoAwaitClosesTheMicAndSendsNoTranscript() async {
        for _ in 0..<30 {
            let rig = Rig { _, speech in
                speech.finishResults = [
                    .fake("should never go", startMs: 0, endMs: 100, finalizedThroughMs: 100)
                ]
            }
            rig.listen(.start)
            rig.listen(.cancel)
            await Self.until("terminal") { rig.sent.statuses.contains { $0.1.isTerminal } }
            try? await Task.sleep(for: .milliseconds(5))
            #expect(!rig.audio.isRunning)
            #expect(rig.sent.transcripts.isEmpty)
            #expect(rig.sent.statuses.filter { $0.1.isTerminal }.map(\.1) == [.cancelled])
        }
    }

    @Test func endThenCancelBeforeBeginCancels() async {
        let rig = Rig()
        rig.listen(.start)
        rig.listen(.end)
        rig.listen(.cancel)
        await Self.until("terminal") { rig.sent.statuses.contains { $0.1.isTerminal } }
        try? await Task.sleep(for: .milliseconds(5))
        #expect(!rig.audio.isRunning && rig.sent.transcripts.isEmpty)
    }

    /// Evaluator item 3 (M13): the real stop composition closes the mic before the key release runs, and the
    /// real configuration starts the ticker (the 32 s backstop fires with no manual tick).
    @Test func theStopHandlerClosesTheMicFirst() async {
        let rig = Rig()
        rig.listen(.start)
        await Self.until { rig.audio.isRunning }
        rig.latch.trigger()
        let order = OrderLog()
        let handler = VoiceWiring<ManualAudioClock>.stopHandler(voice: rig.wiring) { _ in
            order.add(rig.audio.isRunning ? "release, mic open" : "release, mic closed")
        }
        handler(.doubleEsc)
        #expect(order.all == ["release, mic closed"])
    }

    @Test func theLiveConfigurationRunsTheTicker() async {
        let rig = Rig()
        rig.wiring.configure()
        rig.listen(.start)
        await Self.until { rig.audio.isRunning }
        await Self.until { rig.clock.sleeping >= 1 }
        rig.clock.advance(by: .milliseconds(32_000))
        await Self.until("max_duration from the ticker") {
            rig.sent.statuses.contains { $0.1 == .maxDuration }
        }
        rig.wiring.close()
    }

    @Test func clientAppUsesTheStopHandlerAndTheLiveConfiguration() throws {
        let sources = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../Sources/HCClient").standardizedFileURL
        let app = try String(contentsOf: sources.appendingPathComponent("ClientApp.swift"), encoding: .utf8)
        let live = try String(contentsOf: sources.appendingPathComponent("VoiceLive.swift"), encoding: .utf8)
        #expect(app.contains("onStop: VoiceWiring.stopHandler(voice: voice"))
        #expect(live.contains(".configure()"))
    }

    final class OrderLog: @unchecked Sendable {
        private let lock = NSLock()
        private var items: [String] = []
        var all: [String] { lock.withLock { items } }
        func add(_ item: String) { lock.withLock { items.append(item) } }
    }

    @Test func maxDurationIsFinishingThenOneFinalThenFinished() async {  // R3
        let rig = Rig()
        rig.listen(.start)
        await Self.until { rig.audio.isRunning }
        rig.clock.advance(by: .milliseconds(32_000))
        rig.wiring.tick()
        await Self.until { rig.sent.statuses.contains { $0.1 == .finished } }
        #expect(rig.sent.statuses.map(\.1) == [.listening, .maxDuration, .finished])
        #expect(rig.sent.transcripts.filter(\.isFinal).count == 1)
        rig.listen(.end)  // key-up after the cap: nothing more
        try? await Task.sleep(for: .milliseconds(10))
        #expect(rig.sent.statuses.count == 3)
    }

    @Test func oneTerminalPerIDEvenIfTheControllerReportsTwice() {  // V13, mutant 28
        let rig = Rig()
        rig.wiring.report(Self.utt, .cancelled)
        rig.wiring.report(Self.utt, .stopped)
        rig.wiring.report(Self.utt, .finished)
        #expect(rig.sent.statuses.map(\.1) == [.cancelled])
    }

    @Test func aBadIDIsDroppedWithNothingOnTheWire() {  // S6
        let rig = Rig()
        rig.wiring.report("bad", .refused(.badID))
        #expect(rig.sent.all.isEmpty)
    }

    @Test func everyStatusMapsToTheWire() {
        let map: [(ListenStatus, ListenState, ListenRefusalReason?)] = [
            (.listening, .listening, nil), (.finishing, .finishing, nil), (.maxDuration, .maxDuration, nil),
            (.finished, .finished, nil), (.cancelled, .cancelled, nil), (.stopped, .stopped, nil),
            (.timedOut, .timedOut, nil), (.speechFailed(code: 1), .speechFailed, nil),
            (.audioFailed(code: 1), .audioFailed, nil), (.refused(.stopped), .refused, .stopped),
            (.refused(.privateModeInvalid), .refused, .privateModeInvalid),
            (.refused(.busy), .refused, .busy),
            (.refused(.microphoneDenied), .refused, .microphoneDenied),
            (.refused(.microphoneNotDetermined), .refused, .microphoneNotDetermined),
            (.refused(.sttUnavailable(.assetsNotInstalled)), .refused, .sttAssetsNotInstalled),
            (.refused(.sttUnavailable(.assetsDownloading)), .refused, .sttAssetsDownloading),
            (.refused(.sttUnavailable(.localeUnsupported)), .refused, .sttLocaleUnsupported),
            (.refused(.sttUnavailable(.deviceUnsupported)), .refused, .sttDeviceUnsupported),
            (.refused(.speechFailed(code: 2)), .refused, .speechFailed),
            (.refused(.audioFailed(code: 2)), .refused, .audioFailed),
        ]
        for (status, state, reason) in map {
            let wire = VoiceWiring<ManualAudioClock>.wire(status)
            #expect(wire?.0 == state && wire?.1 == reason, "\(status)")
        }
        #expect(VoiceWiring<ManualAudioClock>.wire(.refused(.badID)) == nil)
    }

    @Test func theHelloNeverWaitsForTheSpeechProbe() async {  // S8
        let rig = Rig { _, speech in speech.probeTakes = .seconds(3600) }  // never advanced: never resolves
        rig.wiring.startProbe()
        await Self.until { rig.clock.sleeping == 1 }
        #expect(rig.wiring.capabilities == [])  // read without awaiting
        #expect(rig.wiring.microphone == .granted)
        rig.wiring.close()
        rig.clock.advance(by: .seconds(3600))
        try? await Task.sleep(for: .milliseconds(10))
        #expect(rig.wiring.capabilities == [])  // the cancelled probe never sets it
    }

    @Test func aFinishedProbeAdvertisesOnDeviceSpeech() async {
        let rig = Rig()
        rig.wiring.startProbe()
        await Self.until { rig.wiring.capabilities == [.onDeviceStt] }
        let none = Rig { _, speech in
            speech.probeResult = SpeechProbe(
                transcriberAvailable: false, transcriberLocale: nil, transcriberAssets: .unsupported,
                dictationLocale: nil, dictationAssets: .unsupported)
        }
        none.wiring.startProbe()
        try? await Task.sleep(for: .milliseconds(20))
        #expect(none.wiring.capabilities == [])
    }

    /// R14 (files and the event log: the source scan below).
    @Test func theTranscriptNeverReachesStderr() async throws {
        let canary = "CANARYVOICE_SWIFT_3b9c"
        let pipe = Pipe()
        let saved = dup(STDERR_FILENO)
        dup2(pipe.fileHandleForWriting.fileDescriptor, STDERR_FILENO)
        let rig = Rig { _, speech in
            speech.finishResults = [.fake("say \(canary)", startMs: 0, endMs: 900, finalizedThroughMs: 900)]
        }
        rig.listen(.start)
        await Self.until { rig.audio.isRunning }
        rig.speech.session?.yield(.fake("partial \(canary)", startMs: 0, endMs: 400))
        rig.listen(.end)
        await Self.until { rig.sent.statuses.contains { $0.1 == .finished } }
        fflush(stderr)
        dup2(saved, STDERR_FILENO)
        close(saved)
        try pipe.fileHandleForWriting.close()
        let errText = String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        #expect(!errText.contains(canary))
        #expect(rig.sent.transcripts.contains { $0.text.contains(canary) })  // only on the wire
    }

    @Test func sourcesWriteNothingAndLogNoText() throws {  // R14 scan
        let path = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../Sources/HCClient/VoiceWiring.swift").standardizedFileURL
        let code = try String(contentsOf: path, encoding: .utf8)
        for banned in [
            "fputs", "print(", "FileManager", "write(", "NSLog", "os_log", "Logger(", ".text",
            "ClientEventLog",
            "HeldInputStore", "Journal",
        ] {
            #expect(!code.contains(banned), "\(banned)")
        }
    }
}
