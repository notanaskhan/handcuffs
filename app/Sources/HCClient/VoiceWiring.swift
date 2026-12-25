import Foundation
import HCAudio
import HCProtocol

/// F102 (ADR 0043; docs/sprints/F102.md § 3.1, Rev 2 R3–R5/R15, Rev 3 S1/S6/S8): the client's push-to-talk.
///
/// - The brain's `listen{start}` starts the one `ListenController` with the menu-bar app's utterance id;
///   `end` / `cancel` reach it only for the active id. Mic, recognizer, caps and the stop latch are HCAudio's.
/// - `begin` runs in a task, so an `end` / `cancel` can arrive before it reaches the controller (where it would
///   be a no-op on an idle controller). Each one is also recorded for its id and applied again the moment
///   `begin` returns `.listening`; a cancel wins over an end. The mic is never left open by that race.
/// - Every status leaves as one `listen_status` with that id. Statuses come from `onStatus`, which carries the
///   id; `begin`'s return value is reported too (its silent `.cancelled` has no `onStatus`), and the one
///   terminal per id rule (the last 64 ids) drops the second report. `max_duration` isn't terminal. A
///   malformed id (`.badID`) never reaches the wire.
/// - The hello reads `capabilities` and `microphone` without waiting: the engine probe runs once in the
///   background (`startProbe`); until it has finished, `on_device_stt` isn't advertised.
/// - `send` is the bridge's non-blocking send and never re-enters the controller (F093 / F094 notes).
/// - The transcript leaves only as the controller's `transcript` messages. This file logs and stores nothing.
public final class VoiceWiring<C: Clock>: @unchecked Sendable where C.Duration == Duration {
    public let controller: ListenController<C>
    let send: @Sendable (HCMessage) -> Bool
    let uptimeNs: @Sendable () -> Int64
    let speech: any SpeechBackend
    let audio: any AudioBackend
    let locale: Locale
    private let lock = NSLock()
    private var active: String?
    /// An end or cancel seen for an id whose begin may not have reached the controller yet.
    private var pending: [String: ListenOp] = [:]
    private var closed: [String] = []
    /// ADR 0083: the id whose latest status is `listening`: a mid-utterance echo fallback is re-reported for it.
    private var listeningNow: String?
    private var probed = false
    /// 2026-12-26: told the startup probe's facts (the locale log line); nil: nobody.
    private var probeObserver: (@Sendable (SpeechProbe) -> Void)?
    /// The startup probe's facts, held until the first `listen{start}` (a client that never listens writes no
    /// event log record), and whether that start has been seen and the facts told.
    private var heldProbe: SpeechProbe?
    private var listenSeen = false
    private var probeTold = false
    private var tasks: [Task<Void, Never>] = []
    /// One per `listen{start}`, removed when its begin returns: hands-free starts an utterance per command, so
    /// finished begins must not pile up (ADR 0068 amendment 2026-12-23).
    private var begins: [Int: Task<Void, Never>] = [:]
    private var beginCount = 0
    private let escapes = DispatchQueue(label: "handcuffs.voice.escape", qos: .userInteractive)

    public init(
        audio: any AudioBackend, speech: any SpeechBackend, clock: C, config: ListenConfig = .standard,
        privacy: ListenPrivacy, isStopped: @escaping @Sendable () -> Bool,
        uptimeNs: @escaping @Sendable () -> Int64, send: @escaping @Sendable (HCMessage) -> Bool
    ) {
        self.send = send
        self.uptimeNs = uptimeNs
        self.speech = speech
        self.audio = audio
        locale = config.locale
        let sink = StatusSink()
        controller = ListenController(
            audio: audio, speech: speech, clock: clock, config: config, privacy: privacy,
            isStopped: isStopped,
            uptimeNs: uptimeNs, send: send, onStatus: { id, status in sink.deliver(id, status) })
        sink.set { [weak self] id, status in self?.report(id, status) }
        audio.observeEcho { [weak self] mode in self?.echoChanged(mode) }
    }

    // --- from the brain -------------------------------------------------------------------------------------

    public func handle(_ message: HCMessage) {
        guard case .listen(let body) = message.body, message.agent == HCMessage.sessionAgent else { return }
        let id = body.utteranceId
        let stream = body.stream  // ADR 0088: also stream this utterance's audio for cloud speech
        switch body.op {
        case .start:
            lock.withLock {
                if active == nil { active = id }
                listenSeen = true
            }
            tellProbe()
            let controller = controller
            // Stored under the lock it removes itself with, so a begin that finishes at once is never kept.
            lock.withLock {
                beginCount += 1
                let key = beginCount
                begins[key] = Task { [weak self] in
                    let status = await controller.begin(id: id, stream: stream)
                    if status == .listening {
                        self?.applyPending(id)
                    } else {
                        self?.report(id, status)
                    }
                    self?.beginDone(key)
                }
            }
        case .end:
            if record(id, .end) { controller.end() }
        case .cancel:
            if record(id, .cancel) { controller.cancel() }
        }
    }

    /// Records an end or cancel for the active id (a cancel is never downgraded); false for another id.
    private func record(_ id: String, _ op: ListenOp) -> Bool {
        lock.withLock {
            guard active == id else { return false }
            if pending[id] != .cancel { pending[id] = op }
            return true
        }
    }

    /// Right after `begin` reached listening: an end or cancel that came first is applied now.
    private func applyPending(_ id: String) {
        let op = lock.withLock { pending[id] }
        switch op {
        case .cancel?: controller.cancel()
        case .end?: controller.end()
        default: break
        }
    }

    /// Tap to start (ADR 0068): a user Esc (from the stop tap's thread) cancels the open utterance, like the app's
    /// `listen{cancel}`; nothing is submitted. Off the tap thread: stopping the mic may take a moment.
    public func escape() {
        escapes.async { [weak self] in
            guard let self, let id = self.lock.withLock({ self.active }) else { return }
            if self.record(id, .cancel) { self.controller.cancel() }
        }
    }

    /// The stop path, after the latch is set: the mic closes now instead of at the next tick.
    public func stopNow() { controller.stopNow() }

    /// The deadlines (30 s cap, 32 s backstop, finalize timeout) need ticks.
    public func tick() { controller.tick() }

    /// The probe and the ticker, as `hc-client` runs them (VoiceLive.swift).
    /// ADR 0088: where a streamed utterance's audio goes (a bounded sender to the brain socket). Without it a
    /// `stream: true` listen is transcribed on this Mac only, as before.
    public func enableCloud(_ sender: CloudAudioSender) {
        controller.setCloudSink { sender.accept($0) }
    }

    public func configure() {
        startProbe()
        startTicker()
    }

    public func startTicker(every interval: Duration = .milliseconds(100)) {
        let controller = controller
        track(Task { await controller.runTicker(every: interval) })
    }

    // --- statuses -------------------------------------------------------------------------------------------

    func report(_ id: String, _ status: ListenStatus) {
        guard let (state, reason) = Self.wire(status) else { return }  // .badID: never on the wire
        let allowed: Bool = lock.withLock {
            if closed.contains(id) { return false }
            if state.isTerminal {
                closed.append(id)
                if closed.count > 64 { closed.removeFirst() }
                if active == id { active = nil }
                pending[id] = nil
            }
            return true
        }
        guard allowed else { return }
        let echo = state == .listening ? Self.wire(audio.echoMode) : nil
        lock.withLock { listeningNow = state == .listening ? id : (listeningNow == id ? nil : listeningNow) }
        _ = send(.listenStatus(tsNs: uptimeNs(), utteranceId: id, state: state, reason: reason, echo: echo))
    }

    /// ADR 0083: the mic changed its echo mode mid-utterance (voice processing gave only silence): a listening
    /// utterance is reported `listening` again with the new mode, so the app's speaking guard follows it.
    func echoChanged(_ mode: EchoMode) {
        guard let id = lock.withLock({ listeningNow }) else { return }
        _ = send(
            .listenStatus(
                tsNs: uptimeNs(), utteranceId: id, state: .listening, reason: nil, echo: Self.wire(mode)))
    }

    /// The wire value of the mic's echo mode; a backend that doesn't say is the raw microphone.
    static func wire(_ mode: EchoMode?) -> ListenEcho {
        switch mode {
        case .cancelled?: .cancelled
        case .raw?, nil: .raw
        }
    }

    static func wire(_ status: ListenStatus) -> (ListenState, ListenRefusalReason?)? {
        switch status {
        case .listening: (.listening, nil)
        case .finishing, .endpointed: (.finishing, nil)  // an endpoint ends like a second press
        case .maxDuration: (.maxDuration, nil)
        case .finished: (.finished, nil)
        case .cancelled: (.cancelled, nil)
        case .stopped: (.stopped, nil)
        case .timedOut: (.timedOut, nil)
        case .speechFailed: (.speechFailed, nil)
        case .audioFailed: (.audioFailed, nil)
        case .refused(let refusal): reason(refusal).map { (.refused, $0) }
        }
    }

    static func reason(_ refusal: ListenRefusal) -> ListenRefusalReason? {
        switch refusal {
        case .stopped: .stopped
        case .privateModeInvalid: .privateModeInvalid
        case .busy: .busy
        case .microphoneDenied: .microphoneDenied
        case .microphoneNotDetermined: .microphoneNotDetermined
        case .sttUnavailable(.assetsNotInstalled): .sttAssetsNotInstalled
        case .sttUnavailable(.assetsDownloading): .sttAssetsDownloading
        case .sttUnavailable(.localeUnsupported): .sttLocaleUnsupported
        case .sttUnavailable(.deviceUnsupported): .sttDeviceUnsupported
        case .speechFailed: .speechFailed
        case .audioFailed: .audioFailed
        case .badID: nil
        }
    }

    // --- the hello ------------------------------------------------------------------------------------------

    /// One engine probe in the background; the hello never waits for it (Rev 3 S8).
    /// Set before `configure()`: the startup probe's facts go here once, at the first `listen{start}` (or when
    /// the probe finishes, if a start came first). Closed values only are logged.
    public func observeProbe(_ observer: @escaping @Sendable (SpeechProbe) -> Void) {
        lock.withLock { probeObserver = observer }
    }

    private func tellProbe() {
        let told: (@Sendable (SpeechProbe) -> Void, SpeechProbe)? = lock.withLock {
            guard listenSeen, !probeTold, let probe = heldProbe, let observer = probeObserver else {
                return nil
            }
            probeTold = true
            return (observer, probe)
        }
        if let (observer, probe) = told { observer(probe) }
    }

    public func startProbe() {
        let speech = speech
        let locale = locale
        track(
            Task { [weak self] in
                let probe = await speech.probe(locale: locale)
                self?.lock.withLock { self?.heldProbe = probe }
                self?.tellProbe()
                guard !Task.isCancelled, Self.advertises(SpeechCapability.choose(probe)) else { return }
                self?.lock.withLock { self?.probed = true }
            })
    }

    /// `on_device_stt` once an engine is usable, or once this Mac supports one whose model is only waiting for
    /// (or in) the menu's consented download: the brain then forwards presses, and each press re-probes and
    /// either listens or refuses with the precise `stt_assets_*` reason. No restart after the download.
    static func advertises(_ choice: Result<SpeechEngine, SttUnavailable>) -> Bool {
        switch choice {
        case .success, .failure(.assetsNotInstalled), .failure(.assetsDownloading): true
        case .failure(.localeUnsupported), .failure(.deviceUnsupported): false
        }
    }

    public var capabilities: [ClientCapability] { lock.withLock { probed ? [.onDeviceStt] : [] } }

    public var microphone: PermissionState { audio.microphonePermission().wire }

    public func close() {
        let running = lock.withLock { tasks + Array(begins.values) }
        for task in running { task.cancel() }
    }

    private func beginDone(_ key: Int) {
        lock.withLock { begins[key] = nil }
    }

    /// Begins still running (a diagnostic tests read: it must not grow with the number of utterances).
    var beginsRunning: Int { lock.withLock { begins.count } }

    /// The controller's `onStatus`, connected to `report` once `self` exists. Never blocks (a lock, then a
    /// call outside it).
    final class StatusSink: @unchecked Sendable {
        private let lock = NSLock()
        private var target: (@Sendable (String, ListenStatus) -> Void)?

        func set(_ target: @escaping @Sendable (String, ListenStatus) -> Void) {
            lock.withLock { self.target = target }
        }

        func deliver(_ id: String, _ status: ListenStatus) {
            let target = lock.withLock { self.target }
            target?(id, status)
        }
    }

    private func track(_ task: Task<Void, Never>) {
        lock.withLock {
            tasks.removeAll { $0.isCancelled }
            tasks.append(task)
        }
    }
}
