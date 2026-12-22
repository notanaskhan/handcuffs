import Foundation

/// F102 (contract § 0.4/§ 0.5/§ 0.6, Rev 2 R3/R6/R10/R11a/R13, Rev 3 S2/S7; ADR 0043): voice in the app, without
/// AppKit. Confined to the main queue like the task bar. Returns the task bar's effects; the driver performs them
/// (a `listen` goes to the host like a `task`).
///
/// Tap to start (human 2026-12-22; ADR 0068): the key is pressed once, never held. Releases mean nothing.
/// - Press while idle: the task bar's submit rule first, then the microphone permission (asked once, only here),
///   then the target (captured like the task bar's shortcut, the bar stays closed: the Graphite caption is the
///   UI), then `listen{start}` with a fresh id. A refusal opens the bar with its fixed line; the mic never opens.
///   F185 (ADR 0051): while a task is pending the rule says `.replace`: the press itself never cancels anything;
///   only a non-empty final, submitted like typing, replaces the task.
/// - Listening ends at the end of speech (the client's endpoint, or `quietAfterWords` with no new words), on a
///   second press (`listen{end}`), on Esc (the client's stop tap cancels; nothing is submitted), at the cap, or with
///   "Didn't hear anything." when no words came within `noSpeechWindow` (a cancel). A press within `repeatGap` of
///   the start is the same press (key auto-repeat).
/// - The client's reports for the active id drive the indicator (`MicIndicator`); anything for another id is
///   ignored. The final transcript is submitted through `TaskBarModel.submitVoice` (the bar's one submit path)
///   and arrives before `finished`. One final per id; none after a cancel. A transcript is user intent only: the
///   brain's gate still decides every action.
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
    /// Seconds on a monotonic clock (tests inject one); the caption hint's clock too (system uptime).
    public var now: () -> Double = { ProcessInfo.processInfo.systemUptime }
    /// A second press this soon after the start is the same press (auto-repeat), never an end.
    public static let repeatGap = 0.4
    /// From `mic{listening}`: no words by then ends the utterance with "Didn't hear anything." (a cancel).
    public static let noSpeechWindow = 5.0
    /// After the latest new words: the end of speech if the client's endpoint hasn't said so first (a backstop
    /// for a room too loud for its level detector).
    public static let quietAfterWords = 2.5
    /// How long an end-of-listening line stays in the caption.
    public static let hintSeconds = 3.0
    public static let pauseHintSeconds = 6.0
    private var startedAt: Double?
    private var heardWords = false
    private var quiet = false  // ended because no words came: "Didn't hear anything."
    private var ended = false  // this app asked the client to end (a second press, or quiet after words)
    private var ear: Cancellable?
    private var earGeneration = 0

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

    /// One press of the voice key: starts listening when idle, ends it when listening (a second press).
    public func press(captured: TaskApp?) -> [TaskBarModel.Effect] {
        switch phase {
        case .idle: return start(captured: captured)
        case .opening(let id), .listening(let id):
            guard !cancelled, let startedAt, now() - startedAt >= Self.repeatGap else { return [] }
            return end(id)
        case .finishing: return []
        }
    }

    private func start(captured: TaskApp?) -> [TaskBarModel.Effect] {
        bar.prepareVoice(captured: captured)
        if case .refuse(let line) = bar.decision { return show(line, captured: captured) }
        switch mic.status() {
        case .granted: break
        case .denied: return show(AppText.microphoneOff, captured: captured)
        case .undetermined:
            if !asking {
                asking = true
                mic.request { [weak self] _ in self?.asking = false }
            }
            return show(AppText.allowMicrophone, captured: captured)
        }
        guard let target = bar.target, bar.targetUsable else {
            return show(AppText.noTarget, captured: captured)
        }
        let id = ids.next()
        cancelled = false
        submitted = false
        quiet = false
        ended = false
        heardWords = false
        bar.heard = nil
        bar.notice = nil
        bar.voiceHint = nil
        // F185 (Rev 2 R14): set after the clear above, so the replace notice stays visible.
        if bar.decision == .replace { bar.notice = AppText.replaceNotice }
        phase = .opening(id)
        startedAt = now()
        watch(PTTWatchdog.startWindow)
        return [.send(.listen(id: id, op: .start, app: target.bundleID))]
    }

    /// A refusal at the press: the bar opens with its fixed line (it is too long for the caption).
    private func show(_ line: String, captured: TaskApp?) -> [TaskBarModel.Effect] {
        let effects = bar.open(captured: captured)
        bar.notice = line
        return effects
    }

    private func end(_ id: String) -> [TaskBarModel.Effect] {
        unear()
        ended = true
        phase = .finishing(id)
        return [.send(.listen(id: id, op: .end, app: nil))]
    }

    /// Closing the bar while an utterance is active (Rev 2 R13): cancel it; its final is never submitted.
    public func barClosed() -> [TaskBarModel.Effect] { cancelActive() }

    private func cancelActive() -> [TaskBarModel.Effect] {
        guard let id = activeID, !cancelled else { return [] }
        cancelled = true
        unear()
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
            if case .opening = phase {
                phase = .listening(id)
                if !heardWords { listen(Self.noSpeechWindow) }
            }
        case .finishing, .maxDuration:
            unear()
            phase = .finishing(id)  // the end of speech, or the cap: a second press sends nothing (S7)
            watch(PTTWatchdog.finishingWindow)
        case .refused:
            let line = mic.reason.map(refusalLine) ?? AppText.voiceFailed
            finish(notice: nil)
            return show(line, captured: bar.target)
        case .cancelled:  // Esc (the client's) or a closed bar say nothing; an end that caught nothing does
            finish(notice: submitted || !(quiet || ended) ? nil : nothingHeard)
        case .finished, .timedOut:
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
            if case .listening = phase, case .ok = TaskInput.check(heard.text) {
                heardWords = true
                listen(Self.quietAfterWords)
            }
            return []
        }
        submitted = true
        bar.heard = nil
        if case .empty = TaskInput.check(heard.text) {
            bar.notice = nothingHeard
            return []
        }
        let effects = bar.submitVoice(heard.text)
        if let line = bar.pauseNotice {  // ADR 0063 amendment: the bar is closed; the caption says it plainly
            bar.voiceHint = TaskBarModel.VoiceHint(text: line, until: now() + Self.pauseHintSeconds)
        }
        return effects
    }

    /// Nothing was heard: no words at all ("Didn't hear anything."), or words the recognizer dropped.
    var nothingHeard: String { quiet ? AppText.didNotHear : AppText.didNotCatch }

    /// The tree is gone: its client (and its mic) with it.
    public func treeEnded() -> [TaskBarModel.Effect] {
        unwatch()
        unear()
        phase = .idle
        bar.heard = nil
        return []
    }

    private func finish(notice: String?) {
        unwatch()
        unear()
        phase = .idle
        bar.heard = nil
        guard let notice else { return }
        bar.notice = notice
        bar.voiceHint = TaskBarModel.VoiceHint(text: notice, until: now() + Self.hintSeconds)
    }

    // --- the end of speech, seen from here ----------------------------------------------------------------------

    private func listen(_ seconds: Double) {
        unear()
        earGeneration += 1
        let generation = earGeneration
        ear = scheduler.after(seconds) { [weak self] in self?.heardEnough(generation) }
    }

    private func unear() {
        ear?.cancel()
        ear = nil
    }

    /// No words yet: cancel ("Didn't hear anything."). Words, then quiet: the end of speech (`listen{end}`).
    private func heardEnough(_ generation: Int) {
        guard generation == earGeneration, case .listening(let id) = phase, !cancelled else { return }
        if heardWords {
            perform(end(id))
        } else {
            quiet = true
            perform(cancelActive())
        }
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
