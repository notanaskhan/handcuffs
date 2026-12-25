import Foundation
import HCProtocol

/// One push-to-talk utterance at a time, from microphone to `transcript` messages (F093 contract + Rev 2).
///
/// States: idle → starting → listening → finishing → idle. `begin()` checks the stop latch, private mode,
/// busy and the microphone permission before any await, then moves to `starting` so a second `begin` is
/// busy. After each await (probe, session start) it re-checks the latch and any cancel/end/stopNow that ran
/// meanwhile; if either is set the session is cancelled and the microphone never starts.
///
/// Stop (spec S-7): the latch is read on begin, on every chunk, on every result, right before every send,
/// and on `tick()`. Once seen, the mic stops, the session is cancelled and nothing more is sent, not even
/// an assembled final. Chunks are fed only while listening, for the current capture generation.
///
/// The controller never sleeps: deadlines (finalize timeout, the 32 s backstop) are checked by `tick()`,
/// which the owner calls on a timer (`runTicker`) and tests call directly after moving the clock.
public final class ListenController<C: Clock>: @unchecked Sendable where C.Duration == Duration {
    enum Phase: Equatable {
        case idle, starting, listening, finishing
    }

    /// Why a utterance that is still `starting` must not start (begin() acts on it after its next await).
    enum Abort: Equatable {
        case cancelled, stopped
        case audioFailed(Int)
        case speechFailed(Int)
    }

    /// What to do after the lock is released (decided under it).
    enum Step {
        case none, stop, overflow, early
        case maxDuration(any SpeechSession)
        case finalize(any SpeechSession, Int64)
        case endpoint(any SpeechSession)
        case partial(HCMessage)
        case final(HCMessage)
    }

    /// What `abortOrClose` found under the lock.
    enum Found {
        case none, marked
        case close(Int)
    }

    enum Due {
        case none
        /// The latch is set (or the state was inconsistent) with no utterance to close: stop the mic anyway.
        case orphan
        case stop(Int)
        case timeout(Int)
        case maxDuration(any SpeechSession, Int)
    }

    /// Mutable per-utterance state, only touched under `lock`.
    final class Utterance {
        let generation: Int
        let began: C.Instant
        var id = ""
        var session: (any SpeechSession)?
        var abort: Abort?
        var audioStarted: C.Instant?
        var ended: C.Instant?
        var fedUs: Int64 = 0
        var assembler = TranscriptAssembler()
        var lastPartialText: String?
        var lastPartialAt: C.Instant?
        var startUs: Int64?
        var firstPartialUs: Int64?
        var partialsSent = 0
        var partialsDropped = 0
        var sendFailures = 0
        /// F094: the trailing-pause detector and what it saw.
        var pause: PauseDetector
        var speechEndUs: Int64?
        var speechEndAt: C.Instant?
        var earlyFinalizations = 0
        var earlyFinalizeFailures = 0
        var endpointed = false
        /// The commit status (finishing, cap, endpoint) not reported yet, and whether the mic was stopped for
        /// the finish. Whoever claims the finish first (the finish itself or an early final) reports it.
        var pendingCommit: ListenStatus?
        var finishClaimed = false
        /// The commit status has been reported; until then a final waits here (`finishStarted` sends it).
        var commitReported = false
        var heldFinal: HCMessage?
        /// ADR 0088: this utterance's audio for cloud speech (only when the brain asked and Private mode is off).
        var cloud: CloudAudioTap?

        init(generation: Int, began: C.Instant, endpointing: EndpointConfig) {
            self.generation = generation
            self.began = began
            pause = PauseDetector(config: endpointing)
        }
    }

    let audio: any AudioBackend
    let speech: any SpeechBackend
    let clock: C
    let config: ListenConfig
    let privacy: ListenPrivacy
    let ids: UtteranceIDs
    let isStopped: @Sendable () -> Bool
    let uptimeNs: @Sendable () -> Int64
    let send: @Sendable (HCMessage) -> Bool
    /// F102: every status with its utterance id (a refusal: the id `begin` was given; empty for a plain
    /// `begin()` refused before it minted one).
    let onStatus: @Sendable (String, ListenStatus) -> Void
    let onSpan: @Sendable (ListenSpan) -> Void

    let lock = NSLock()
    /// Work started by an audio callback (stop on a chunk, the caps, an interrupt) runs here, never on the
    /// tap thread: the engine is never stopped from inside its own tap.
    let audioQueue: DispatchQueue
    var phase = Phase.idle
    var current: Utterance?
    var generation = 0
    var cachedProbe: SpeechProbe?
    /// ADR 0088: where cloud audio events go (the client's bounded sender); nil: never streamed.
    var cloudSink: (@Sendable (CloudAudioEvent) -> Void)?
    /// 2026-12-26: the recognizer's hint words (`SpeechHints`), read at every listen start; nil: none.
    var hintSource: (@Sendable () -> [String])?
    var handled = 0

    public init(
        audio: any AudioBackend, speech: any SpeechBackend, clock: C, config: ListenConfig = .standard,
        privacy: ListenPrivacy = .off, audioQueue: DispatchQueue = ListenQueue.make(),
        ids: UtteranceIDs = UtteranceIDs(),
        isStopped: @escaping @Sendable () -> Bool, uptimeNs: @escaping @Sendable () -> Int64,
        send: @escaping @Sendable (HCMessage) -> Bool,
        onStatus: @escaping @Sendable (String, ListenStatus) -> Void = { _, _ in },
        onSpan: @escaping @Sendable (ListenSpan) -> Void = { _ in }
    ) {
        self.audioQueue = audioQueue
        self.audio = audio
        self.speech = speech
        self.clock = clock
        var config = config
        config.endpointing = config.endpointing.validated()
        self.config = config
        self.privacy = privacy
        self.ids = ids
        self.isStopped = isStopped
        self.uptimeNs = uptimeNs
        self.send = send
        self.onStatus = onStatus
        self.onSpan = onSpan
    }

    /// Results processed so far (all utterances): a diagnostic counter tests synchronise on.
    public var resultsHandled: Int { lock.withLock { handled } }

    /// No utterance is starting, listening or finishing.
    public var isIdle: Bool { lock.withLock { phase == .idle } }

    /// The state invariant tests check: listening or finishing always has an utterance.
    public var invariantHolds: Bool {
        lock.withLock { !(phase == .listening || phase == .finishing) || current != nil }
    }

    /// Forget the cached probe, so the next `begin` asks the recognizer again.
    public func refreshCapability() {
        lock.withLock { cachedProbe = nil }
    }

    /// Push-to-talk down with an id this controller mints (the manual check tool, the F093 tests).
    public func begin() async -> ListenStatus { await start(id: nil) }

    /// F102 (Rev 2 R5, Rev 3 S6): push-to-talk down for the utterance id the menu-bar app minted. Every status
    /// for it carries that id. A malformed id is `.refused(.badID)`; nothing is read or started.
    public func begin(id: String) async -> ListenStatus { await begin(id: id, stream: false) }

    /// ADR 0088: `stream` (the brain's `listen.stream`): also hand this utterance's audio, from the moment
    /// voice detection hears speech (with 300 ms pre-roll), to the cloud sink. Never in Private mode.
    public func begin(id: String, stream: Bool) async -> ListenStatus {
        guard Self.isUtteranceID(id) else { return refuse(.badID, id: id) }
        return await start(id: id, stream: stream)
    }

    /// ADR 0088: the sink for streamed audio (set once by the client's wiring).
    public func setCloudSink(_ sink: (@Sendable (CloudAudioEvent) -> Void)?) {
        lock.withLock { cloudSink = sink }
    }

    /// The recognizer's hint words (set once by the client's wiring). Read off the lock, once per listen start
    /// and on `refreshHints`; never logged.
    public func setHintSource(_ source: (@Sendable () -> [String])?) {
        lock.withLock { hintSource = source }
    }

    /// The front app changed: an open utterance's recognizer gets fresh hints (in the background; the mic and
    /// the results never wait for it). Nothing when idle or without a source.
    public func refreshHints() {
        let found: (session: any SpeechSession, source: @Sendable () -> [String])? = lock.withLock {
            guard phase == .listening, let session = current?.session, let source = hintSource else {
                return nil
            }
            return (session, source)
        }
        guard let found else { return }
        Task.detached(priority: .utility) { await found.session.setHints(found.source()) }
    }

    /// `utt_` + 1…64 of A–Z, a–z, 0–9, `_`, `-` (the v1 `utterance_id`).
    public static func isUtteranceID(_ id: String) -> Bool {
        let bytes = Array(id.utf8)
        guard id.hasPrefix("utt_"), bytes.count > 4, bytes.count <= 68 else { return false }
        return bytes.dropFirst(4).allSatisfy {
            (0x30...0x39).contains($0) || (0x41...0x5A).contains($0) || (0x61...0x7A).contains($0)
                || $0 == 0x5F
                || $0 == 0x2D
        }
    }

    func start(id given: String?, stream: Bool = false) async -> ListenStatus {
        if isStopped() { return refuse(.stopped, id: given ?? "") }
        if privacy == .invalid { return refuse(.privateModeInvalid, id: given ?? "") }
        let utterance: Utterance? = lock.withLock {
            guard phase == .idle else { return nil }
            generation += 1
            phase = .starting
            current = Utterance(generation: generation, began: clock.now, endpointing: config.endpointing)
            current?.id = given ?? ""
            if stream, privacy == .off, let given, let sink = cloudSink {
                current?.cloud = CloudAudioTap(utteranceId: given, emit: sink)
            }
            return current
        }
        guard let utterance else { return refuse(.busy, id: given ?? "") }
        switch audio.microphonePermission() {
        case .granted: break
        case .denied: return abandon(utterance, .microphoneDenied)
        case .notDetermined: return abandon(utterance, .microphoneNotDetermined)
        }
        if given == nil { lock.withLock { utterance.id = ids.next() } }
        let probe: SpeechProbe
        if let cached = lock.withLock({ cachedProbe }) {
            probe = cached
        } else {
            probe = await speech.probe(locale: config.locale)
        }
        if let aborted = await abortIfNeeded(utterance, session: nil) { return aborted }
        let engine: SpeechEngine
        switch SpeechCapability.choose(probe) {
        case .success(let chosen):
            engine = chosen
            lock.withLock { cachedProbe = probe }
        case .failure(let reason):
            // Only a usable probe is cached: assets can finish downloading while the client runs (the menu's
            // consented download), so the next press asks the recognizer again.
            lock.withLock { cachedProbe = nil }
            return abandon(utterance, .sttUnavailable(reason))
        }
        let session: any SpeechSession
        do {
            let hints = lock.withLock { hintSource } ?? { [] }
            session = try await speech.startSession(engine: engine, hints: hints)
        } catch {
            return abandon(utterance, .speechFailed(code: error.code))
        }
        if let aborted = await abortIfNeeded(utterance, session: session) { return aborted }
        lock.withLock { utterance.session = session }
        let gen = utterance.generation
        do {
            try audio.start(
                format: session.format, onChunk: { [weak self] in self?.chunk($0, gen) },
                onInterrupt: { [weak self] in self?.interrupted($0, gen) })
        } catch {
            await session.cancel()
            let refusal: ListenRefusal =
                error == .permissionDenied ? .microphoneDenied : .audioFailed(code: error.code)
            return abandon(utterance, refusal)
        }
        let running: Bool = lock.withLock {
            // Security review HIGH: only the utterance this begin owns, still starting, may go live.
            guard current === utterance, phase == .starting, utterance.abort == nil, !isStopped() else {
                return false
            }
            phase = .listening
            let now = clock.now
            utterance.audioStarted = now
            utterance.startUs = Self.micros(utterance.began.duration(to: now))
            return true
        }
        guard running else {
            audio.stop()
            if let aborted = await abortIfNeeded(utterance, session: session) { return aborted }
            await session.cancel()
            lock.withLock {
                if current === utterance {
                    current = nil
                    phase = .idle
                }
            }
            return .cancelled
        }
        consume(session.results, gen)
        onStatus(utterance.id, .listening)
        return .listening
    }

    /// Push-to-talk up: stop the mic, then finalize; one final follows when the results end.
    public func end() {
        let action: (session: any SpeechSession, gen: Int)? = lock.withLock {
            if phase == .starting {
                current?.abort = current?.abort ?? .cancelled
                return nil
            }
            return beginFinishingLocked(.finishing)
        }
        if let action { finishStarted(action.session, action.gen) }
    }

    /// Drop this utterance: nothing more is sent.
    public func cancel() { terminate(.cancelled, gen: nil) }

    /// The stop path (StopController's onStop calls this when wired): same as seeing the latch.
    public func stopNow() {
        if !abortOrClose(.stopped) { audio.stop() }
    }

    /// Checks the latch and the deadlines against the clock.
    public func tick() {
        let latched = isStopped()
        let due: Due = lock.withLock {
            if phase != .idle && phase != .starting && current == nil {
                phase = .idle  // defence in depth: never "live" without an utterance
                return .orphan
            }
            guard let utterance = current else { return latched ? .orphan : .none }
            let now = clock.now
            switch phase {
            case .idle: return latched ? .orphan : .none
            case .starting:
                if latched { utterance.abort = .stopped }
                return .none
            case .listening:
                if latched { return .stop(utterance.generation) }
                if let started = utterance.audioStarted, started.duration(to: now) >= config.backstop,
                    let action = beginFinishingLocked(.maxDuration)
                {
                    return .maxDuration(action.session, action.gen)
                }
                return .none
            case .finishing:
                if latched { return .stop(utterance.generation) }
                if let ended = utterance.ended, ended.duration(to: now) >= config.finalizeTimeout {
                    return .timeout(utterance.generation)
                }
                return .none
            }
        }
        switch due {
        case .none: break
        case .orphan: audio.stop()
        case .stop(let gen): terminate(.stopped, gen: gen)
        case .maxDuration(let session, let gen): finishStarted(session, gen)
        case .timeout(let gen): close(gen, status: .timedOut, outcome: .timedOut)
        }
    }

    /// Calls `tick()` every `interval` until the task is cancelled (the real owner's timer).
    public func runTicker(every interval: Duration) async {
        while !Task.isCancelled {
            try? await clock.sleep(for: interval)
            tick()
        }
    }

    static func micros(_ duration: Duration) -> Int64 {
        let parts = duration.components
        return parts.seconds * 1_000_000 + parts.attoseconds / 1_000_000_000_000
    }
}
