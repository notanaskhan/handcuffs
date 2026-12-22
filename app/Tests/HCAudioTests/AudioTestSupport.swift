import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// Every F093 test lives in this suite (extended across files), so `swift test --filter HCAudioTests` runs
/// them all. Fakes only: no microphone, no recognizer, no TCC.
@Suite struct HCAudioTests {}

/// Paths found from this file, so tests need no bundle or working directory.
enum AudioPaths {
    static let tests = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    static let allTests = tests.deletingLastPathComponent()
    static let app = allTests.deletingLastPathComponent()
    static let allSources = app.appendingPathComponent("Sources")
    static let repo = app.deletingLastPathComponent()
    static let fixtures = repo.appendingPathComponent("protocol/fixtures/valid")
}

/// Thread-safe recorder for what the controller hands out.
final class Box<Value: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [Value] = []

    var all: [Value] { lock.withLock { items } }
    func add(_ item: Value) { lock.withLock { items.append(item) } }
}

final class Flag: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false
    /// Flips to true on the Nth read (0 = never by itself).
    var flipOnRead = 0
    private var reads = 0
    /// Runs (outside the flag's lock) on the read whose number is `hookOnRead`.
    var hookOnRead = 0
    var hook: (@Sendable () -> Void)?

    var isSet: Bool {
        let (result, fire): (Bool, (@Sendable () -> Void)?) = lock.withLock {
            reads += 1
            if flipOnRead > 0, reads >= flipOnRead { value = true }
            return (value, reads == hookOnRead ? hook : nil)
        }
        fire?()
        return result
    }

    var readCount: Int { lock.withLock { reads } }

    func set() { lock.withLock { value = true } }
}

/// One controller over the fakes, with everything it sends, reports and measures recorded.
final class Rig: @unchecked Sendable {
    let log = CallLog()
    let clock = ManualAudioClock()
    let audio: FakeAudioBackend
    let speech: FakeSpeechBackend
    let latch = Flag()
    let sent = Box<HCMessage>()
    let statuses = Box<ListenStatus>()
    /// F102: every status with the utterance id `onStatus` carried.
    let tagged = Box<(String, ListenStatus)>()
    let spans = Box<ListenSpan>()
    var sendSucceeds = true
    /// Runs inside `onStatus`, after the status is recorded (tap to start: the F094 MEDIUM tests).
    var statusHook: (@Sendable (ListenStatus) -> Void)?
    var privacy: ListenPrivacy = .off
    var config = ListenConfig.standard
    /// The controller's audio queue; a test may suspend it to hold queued work (F094 race test).
    let audioQueue = ListenQueue.make()
    private var built: ListenController<ManualAudioClock>?

    init() {
        audio = FakeAudioBackend(log: log)
        speech = FakeSpeechBackend(log: log, clock: clock)
    }

    var controller: ListenController<ManualAudioClock> {
        if let built { return built }
        let made = ListenController(
            audio: audio, speech: speech, clock: clock, config: config, privacy: privacy,
            audioQueue: audioQueue,
            ids: UtteranceIDs(random: { 0xABCD_EF01_2345 }),
            isStopped: { [latch] in latch.isSet }, uptimeNs: { [clock] in clock.nowNs },
            send: { [sent, weak self] message in
                sent.add(message)
                return self?.sendSucceeds ?? true
            },
            onStatus: { [statuses, tagged, weak self] id, status in
                statuses.add(status)
                tagged.add((id, status))
                self?.statusHook?(status)
            }, onSpan: { [spans] in spans.add($0) })
        built = made
        return made
    }

    var session: FakeSpeechSession? { speech.session }
    var transcripts: [TranscriptBody] {
        sent.all.compactMap { message in
            if case .transcript(let body) = message.body { return body }
            return nil
        }
    }
    var partials: [TranscriptBody] { transcripts.filter { !$0.isFinal } }
    var finals: [TranscriptBody] { transcripts.filter(\.isFinal) }

    /// begin() that must reach listening.
    func listen() async {
        let status = await controller.begin()
        #expect(status == .listening)
    }
}

/// Waits (real time, bounded) for something another task does. Only for asynchrony, never for the clock.
func eventually(
    _ what: String = "", sourceLocation: SourceLocation = #_sourceLocation, _ condition: () -> Bool
) async {
    for _ in 0..<2000 {
        if condition() { return }
        try? await Task.sleep(for: .milliseconds(1))
    }
    Issue.record("never happened: \(what)", sourceLocation: sourceLocation)
}

/// Lets other tasks run, so a negative check ("nothing more was sent") means something.
func settle() async {
    for _ in 0..<20 {
        await Task.yield()
        try? await Task.sleep(for: .milliseconds(1))
    }
}
