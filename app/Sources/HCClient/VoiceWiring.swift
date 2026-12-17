import Foundation
import HCAudio
import HCProtocol

/// F102 (ADR 0043; docs/sprints/F102.md § 3.1, Rev 2 R3–R5/R15, Rev 3 S1/S6/S8): the client's push-to-talk.
///
/// - The brain's `listen{start}` starts the one `ListenController` with the menu-bar app's utterance id;
///   `end` / `cancel` reach it only for the active id. Mic, recognizer, caps and the stop latch are HCAudio's.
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
    private var closed: [String] = []
    private var probed = false
    private var tasks: [Task<Void, Never>] = []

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
    }

    // --- from the brain -------------------------------------------------------------------------------------

    public func handle(_ message: HCMessage) {
        guard case .listen(let body) = message.body, message.agent == HCMessage.sessionAgent else { return }
        let id = body.utteranceId
        switch body.op {
        case .start:
            lock.withLock { if active == nil { active = id } }
            let controller = controller
            track(
                Task { [weak self] in
                    let status = await controller.begin(id: id)
                    if status != .listening { self?.report(id, status) }
                })
        case .end:
            if lock.withLock({ active == id }) { controller.end() }
        case .cancel:
            if lock.withLock({ active == id }) { controller.cancel() }
        }
    }

    /// The stop path, after the latch is set: the mic closes now instead of at the next tick.
    public func stopNow() { controller.stopNow() }

    /// The deadlines (30 s cap, 32 s backstop, finalize timeout) need ticks.
    public func tick() { controller.tick() }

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
            }
            return true
        }
        guard allowed else { return }
        _ = send(.listenStatus(tsNs: uptimeNs(), utteranceId: id, state: state, reason: reason))
    }

    static func wire(_ status: ListenStatus) -> (ListenState, ListenRefusalReason?)? {
        switch status {
        case .listening: (.listening, nil)
        case .finishing: (.finishing, nil)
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
    public func startProbe() {
        let speech = speech
        let locale = locale
        track(
            Task { [weak self] in
                let probe = await speech.probe(locale: locale)
                guard !Task.isCancelled, case .success = SpeechCapability.choose(probe) else { return }
                self?.lock.withLock { self?.probed = true }
            })
    }

    public var capabilities: [ClientCapability] { lock.withLock { probed ? [.onDeviceStt] : [] } }

    public var microphone: PermissionState { audio.microphonePermission().wire }

    public func close() {
        let running = lock.withLock { tasks }
        for task in running { task.cancel() }
    }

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
