import Foundation

/// F102 (contract § 0.4/§ 0.5/§ 0.6, Rev 2 R3/R6/R10/R11a/R13, Rev 3 S2/S7; ADR 0043): push-to-talk in the
/// app, without AppKit. Confined to the main queue like the task bar. Returns the task bar's effects; the
/// driver performs them (a `listen` goes to the host like a `task`).
///
/// - Press: the task bar's submit rule first (a refusal shows its fixed line and the mic never opens), then the
///   microphone permission (asked once, only here), then the target (captured like the task bar's shortcut), then
///   `listen{start}` with a fresh id. Auto-repeat presses do nothing. F185 (ADR 0051): while a task is pending the
///   rule says `.replace`: the mic opens with the notice "Your new task will replace the current one."; the press
///   itself never cancels anything; only a non-empty final, submitted like typing, replaces the task.
/// - Release: `listen{end}`, once, and never after the client hit its cap (`max_duration`) or after a cancel.
/// - The client's reports for the active id drive the indicator (`MicIndicator`); anything for another id is
///   ignored. The final transcript is submitted through `TaskBarModel.submitVoice` (the bar's one submit path)
///   and arrives before `finished`. One final per id; none after a cancel.
/// - Closing the bar while listening cancels the utterance; nothing is submitted.
/// - The watchdog (PTTWatchdog) is re-armed on every report: on expiry `listen{cancel}`, then the menu's Stop.
public final class PTTModel: @unchecked Sendable {
    public enum Phase: Sendable, Equatable {
        case idle
        case opening(String)
        case listening(String)
        case finishing(String)
    }

    let bar: TaskBarModel
    let ids: UtteranceIDSource
    let mic: MicAccess
    let scheduler: Scheduler
    let perform: ([TaskBarModel.Effect]) -> Void
    public private(set) var phase: Phase = .idle {
        didSet { bar.voice = indicator }
    }
    private var asking = false
    private var cancelled = false  // the active id was cancelled: its final is dropped
    private var submitted = false  // the active id's final went to the bar
    private var watchdog: Cancellable?
    private var watchGeneration = 0
    /// ADR 0065: asked on a speech refusal (not installed, downloading, or no client voice); a non-nil line
    /// (the menu's download offer or its progress) replaces "isn't ready". Never starts a download.
    public var speechHint: (() -> String?)?
    /// Seconds on a monotonic clock (tests inject one). A press released within `shortHold` that caught no words
    /// says to hold the key while speaking: starting the mic takes a few hundred ms, so a tap records almost nothing.
    public var now: () -> Double = { ProcessInfo.processInfo.systemUptime }
    public static let shortHold = 1.5
    private var pressedAt: Double?
    private var heldBriefly = false

    public init(
        bar: TaskBarModel, ids: UtteranceIDSource, mic: MicAccess, scheduler: Scheduler,
        perform: @escaping ([TaskBarModel.Effect]) -> Void
    ) {
        self.bar = bar
        self.ids = ids
        self.mic = mic
        self.scheduler = scheduler
        self.perform = perform
        bar.voiceActive = { [weak self] in self?.phase != .idle }
        bar.onClose = { [weak self] in self?.barClosed() ?? [] }
    }

    public var indicator: MicIndicator.State {
        switch phase {
        case .idle: .off
        case .opening: .opening
        case .listening: .listening
        case .finishing: .finishing
        }
    }

    var activeID: String? {
        switch phase {
        case .idle: nil
        case .opening(let id), .listening(let id), .finishing(let id): id
        }
    }

    // --- the key ----------------------------------------------------------------------------------------------

    public func press(captured: TaskApp?) -> [TaskBarModel.Effect] {
        guard phase == .idle else { return [] }
        var effects = bar.open(captured: captured)
        if case .refuse(let line) = bar.decision {
            bar.notice = line
            return effects
        }
        switch mic.status() {
        case .granted: break
        case .denied:
            bar.notice = AppText.microphoneOff
            return effects
        case .undetermined:
            bar.notice = AppText.allowMicrophone
            if !asking {
                asking = true
                mic.request { [weak self] _ in self?.asking = false }
            }
            return effects
        }
        guard let target = bar.target, bar.targetUsable else {
            bar.notice = AppText.noTarget
            return effects
        }
        let id = ids.next()
        cancelled = false
        submitted = false
        bar.heard = nil
        bar.notice = nil
        // F185 (Rev 2 R14): set after the clear above, so the replace notice stays visible.
        if bar.decision == .replace { bar.notice = AppText.replaceNotice }
        phase = .opening(id)
        pressedAt = now()
        heldBriefly = false
        watch(PTTWatchdog.startWindow)
        effects.append(.send(.listen(id: id, op: .start, app: target.bundleID)))
        return effects
    }

    public func release() -> [TaskBarModel.Effect] {
        if activeID != nil, !cancelled, let pressedAt, phase.isOpenOrListening {
            heldBriefly = now() - pressedAt < Self.shortHold
        }
        guard case .opening(let id) = phase, !cancelled else {
            if case .listening(let id) = phase, !cancelled {
                phase = .finishing(id)
                return [.send(.listen(id: id, op: .end, app: nil))]
            }
            return []
        }
        phase = .finishing(id)
        return [.send(.listen(id: id, op: .end, app: nil))]
    }

    /// Esc or losing focus while an utterance is active (Rev 2 R13): cancel it; its final is never submitted.
    public func barClosed() -> [TaskBarModel.Effect] {
        guard let id = activeID, !cancelled else { return [] }
        cancelled = true
        if case .opening = phase { phase = .finishing(id) }
        if case .listening = phase { phase = .finishing(id) }
        return [.send(.listen(id: id, op: .cancel, app: nil))]
    }

    /// The host refused a `listen` line (no tree, or its outbox is full).
    public func sendFailed(_ message: AppChannelCodec.AppMessage) -> [TaskBarModel.Effect] {
        guard case .listen(let id, .start, _) = message, activeID == id else { return [] }
        finish(notice: AppText.busyRetry)
        return []
    }

    // --- from the brain ---------------------------------------------------------------------------------------

    public func voice(_ message: AppChannelCodec.BrainMessage) -> [TaskBarModel.Effect] {
        switch message {
        case .mic(let mic): return report(mic)
        case .heard(let heard): return transcript(heard)
        default: return []
        }
    }

    func report(_ mic: AppChannelCodec.Mic) -> [TaskBarModel.Effect] {
        guard let id = activeID, mic.id == id else { return [] }
        switch mic.state {
        case .listening:
            watch(PTTWatchdog.listeningWindow)
            if case .finishing = phase {
                // The client's start raced the key-up (or a bar close): say it again, so the mic closes.
                return [.send(.listen(id: id, op: cancelled ? .cancel : .end, app: nil))]
            }
            if case .opening = phase { phase = .listening(id) }
        case .finishing, .maxDuration:
            phase = .finishing(id)  // after the cap the key-up sends nothing (S7)
            watch(PTTWatchdog.finishingWindow)
        case .refused:
            finish(notice: mic.reason.map(refusalLine) ?? AppText.voiceFailed)
        case .finished, .cancelled, .timedOut:
            finish(notice: submitted ? nil : nothingHeard)
        case .stopped:
            finish(notice: submitted ? nil : AppText.stopped)
        case .speechFailed, .audioFailed:
            finish(notice: submitted ? nil : AppText.voiceFailed)
        }
        return []
    }

    func refusalLine(_ reason: AppChannelCodec.MicReason) -> String {
        switch reason {
        case .sttAssetsNotInstalled, .sttAssetsDownloading, .noClientVoice:
            speechHint?() ?? AppText.micRefused(reason)
        default: AppText.micRefused(reason)
        }
    }

    func transcript(_ heard: AppChannelCodec.Heard) -> [TaskBarModel.Effect] {
        guard let id = activeID, heard.id == id, !cancelled, !submitted else { return [] }
        guard heard.final else {
            bar.heard = heard.text
            return []
        }
        submitted = true
        bar.heard = nil
        if case .empty = TaskInput.check(heard.text) {
            bar.notice = nothingHeard
            return []
        }
        return bar.submitVoice(heard.text)
    }

    /// Nothing was heard: after a quick tap, say how push-to-talk works instead of "didn't catch that".
    var nothingHeard: String { heldBriefly && !cancelled ? AppText.holdWhileSpeaking : AppText.didNotCatch }

    /// The tree is gone: its client (and its mic) with it.
    public func treeEnded() -> [TaskBarModel.Effect] {
        unwatch()
        phase = .idle
        bar.heard = nil
        return []
    }

    private func finish(notice: String?) {
        unwatch()
        phase = .idle
        bar.heard = nil
        if let notice { bar.notice = notice }
    }

    // --- the watchdog (Rev 2 R6) ------------------------------------------------------------------------------

    private func watch(_ seconds: Double) {
        unwatch()
        watchGeneration += 1
        let generation = watchGeneration
        watchdog = scheduler.after(seconds) { [weak self] in self?.expired(generation) }
    }

    private func unwatch() {
        watchdog?.cancel()
        watchdog = nil
    }

    private func expired(_ generation: Int) {
        guard generation == watchGeneration, let id = activeID else { return }
        watchGeneration += 1
        let next = watchGeneration
        perform([.send(.listen(id: id, op: .cancel, app: nil))])
        cancelled = true
        watchdog = scheduler.after(PTTWatchdog.cancelGrace) { [weak self] in
            guard let self, next == self.watchGeneration, self.activeID != nil else { return }
            self.bar.notice = AppText.voiceStopped
            self.perform([.stop])
        }
    }
}

extension PTTModel.Phase {
    var isOpenOrListening: Bool {
        switch self {
        case .opening, .listening: true
        case .idle, .finishing: false
        }
    }
}
