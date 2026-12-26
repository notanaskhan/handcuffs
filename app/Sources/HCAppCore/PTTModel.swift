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
/// - Hands-free (ADR 0068 amendment 2026-12-23, human: "i just want it to be able to do it just by voice"): the
///   first press turns listening mode on (`handsFree`). The client ends each utterance on a smart pause (its
///   endpoint); its final is classified (`HandsFreeCommand`): a task goes through the bar's submit path, "stop" /
///   "cancel" alone reach the menu's Stop (only while a task is pending), "stop listening" turns the mode off,
///   filler and single words are ignored. Then the next utterance starts (`listen{start}`, a fresh id and a fresh
///   recognizer session in the client). The mode ends on a second press (what was heard so far is still sent),
///   "stop listening", a Stop (spoken, the menu's or double Esc: the tree ends; ADR 0068), the watchdog, the Mac
///   locking or sleeping (`systemSuspended`; never turned back on by itself), the microphone permission or
///   Private mode refusing, or `maxQuickEnds` utterances in a row that end at once with no words. Never on a
///   task's end, whatever it was (human 2026-12-25, PTTResume.swift): a failed, refused or errored task, a
///   closed bar, a target app that quit, a tree that ended without a Stop (it resumes on the next one), a speech
///   failure (retried, bounded by `maxQuickEnds`) or Housefly's voice never reporting its end. No time limit and no wake word (ADR 0068 amendment 2026-12-24): while a task runs
///   everything said joins it as a follow-up; after it ends, the next request carries it (the brain's carry
///   window decides). Esc (the client's) cancels only the utterance in progress; listening goes on. A press
///   within `repeatGap` of the mode's start is the same press; a press while Housefly speaks only stops the speech.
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
    public internal(set) var phase: Phase = .idle {
        didSet { bar.voice = indicator }
    }
    private var asking = false
    var cancelled = false  // the active id was cancelled: its final is dropped
    var submitted = false  // the active id's final went to the bar
    /// v0.2 spoken answers (PTTSpeak.swift): Housefly is speaking; every transcript is dropped meanwhile.
    public internal(set) var speaking = false {
        didSet {
            if !speaking { disarmSpeechGuard() }
            if speaking != oldValue { onSpeaking?(speaking) }
        }
    }
    /// App channel 1.15 (ADR 0086): told each time Housefly's voice starts or ends (the wiring sends `speaking{on}`
    /// so the brain acts on no partial speech while Housefly talks).
    public var onSpeaking: ((Bool) -> Void)?
    /// Security pass MEDIUM: transcripts are still dropped until this time after speech ends (speaker latency,
    /// room echo) while the mic has no echo cancellation.
    var quietUntil: Double = 0
    /// ADR 0083 spoken barge-in (PTTBargeIn.swift).
    var echo = EchoGuard()
    /// ADR 0083: stops Housefly's speech now (the wiring's AnswerSpeaker); called when the user's voice cuts in.
    public var stopSpeech: (() -> Void)?
    /// ADR 0083 voice confirmation (PTTCard.swift): the card voice may answer, if one is up; answering it (true:
    /// a reply was sent); speaking the re-ask. Set by the wiring; nil seams mean no voice answers.
    public var cardAsk: (() -> VoiceConfirm.Ask?)?
    public var answerCard: ((_ card: String, _ yes: Bool) -> Bool)?
    public var askAgain: ((VoiceConfirm.Ask) -> Void)?
    var cardMisses: (card: String, misses: Int)?
    var asked: AskedCard?
    /// ADR 0083: the client's mic cancels echo (its latest `listening` said so); spoken barge-in is on.
    public var echoCancelled: Bool { echo.cancelled }
    private var watchdog: Cancellable?
    private var watchGeneration = 0
    var settle: Cancellable?  // PTTSettle: ends the utterance once its words stop changing
    var settleGeneration = 0
    var previousHeard: String?
    /// ADR 0065: asked on a speech refusal (not installed, downloading, or no client voice); a non-nil line
    /// (the menu's download offer or its progress) replaces "isn't ready". Never starts a download.
    public var speechHint: (() -> String?)?
    /// Seconds on a monotonic clock (tests inject one); the caption hint's clock too (system uptime).
    public var now: () -> Double = { ProcessInfo.processInfo.systemUptime }
    /// A second press this soon after the start is the same press (auto-repeat), never an end.
    public static let repeatGap = 0.4
    /// How long an end-of-listening line stays in the caption.
    public static let hintSeconds = 3.0
    public static let pauseHintSeconds = 6.0
    private var startedAt: Double?
    /// The bundle id the last utterance was started for: the next one's when the target can't be used any more
    /// (`listen.app` only warms the route; every submit checks the target again).
    var listenApp: String?
    /// PTTResume: the tree ended without a Stop while listening was on; the next ready tree reopens the mic.
    var resumeOnReady = false
    /// The open utterance is the mode's first (a refusal of it is the press's own: no retry).
    var firstOfMode = false
    /// PTTSpeak: ends `speaking` if the speaker never reports its end.
    var speechGuard: Cancellable?
    var speechGuardGeneration = 0
    /// When the active utterance was opened (PTTCard: only one opened after a question may answer it).
    var utteranceStartedAt: Double? { activeID == nil ? nil : startedAt }
    var heardWords = false
    var ended = false  // this app asked the client to end (the second press)
    /// Hands-free listening mode is on: each utterance that ends starts the next.
    public internal(set) var handsFree = false {
        didSet { bar.voice = indicator }
    }
    private var modeStartedAt: Double?
    var turnedOff = false  // the user turned the mode off; the last utterance's end says so
    var quickEnds = 0
    /// Utterances in a row that end within `quickEndSeconds` of their start with no words: then the mode stops
    /// (a client that ends every utterance at once would otherwise loop).
    public static let maxQuickEnds = 3
    public static let quickEndSeconds = 1.0
    /// The "is this meant for Housefly" seam (general-agent.md § 6): a task or follow-up for which it says false is
    /// dropped silently. Phase A: all speech is for Housefly (the classifier comes later; it gets the cleaned text
    /// and whether a task is running).
    public var addressedToHousefly: (_ text: String, _ taskRunning: Bool) -> Bool = { _, _ in true }

    public init(
        bar: TaskBarModel, ids: UtteranceIDSource, mic: MicAccess, scheduler: Scheduler,
        perform: @escaping ([TaskBarModel.Effect]) -> Void
    ) {
        self.bar = bar
        self.ids = ids
        self.mic = mic
        self.scheduler = scheduler
        self.perform = perform
        // fix-actions: between utterances in listening mode a typed task goes (it was refused "Already listening."
        // for as long as listening stayed on); an open utterance still refuses it (R11a)
        bar.voiceActive = { [weak self] in self.map { $0.phase != .idle } ?? false }
        bar.onClose = { [weak self] in self?.barClosed() ?? [] }
    }

    public var indicator: MicIndicator.State {
        switch phase {
        case .idle: handsFree ? .listening : .off  // between utterances the mic is still on: say so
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

    /// One press of the voice key: turns hands-free listening on when idle, off when on (a second press); while
    /// Housefly speaks it only stops the speech.
    public func press(captured: TaskApp?) -> [TaskBarModel.Effect] {
        if speaking { return bargeIn() }  // a press while Housefly talks only cuts it off (PTTSpeak)
        if handsFree {
            guard let modeStartedAt, now() - modeStartedAt >= Self.repeatGap else { return [] }
            return listeningOff()
        }
        switch phase {
        case .idle:
            let effects = start(captured: captured)
            if case .opening = phase {
                handsFree = true
                firstOfMode = true
                turnedOff = false
                quickEnds = 0
                modeStartedAt = now()
            }
            return effects
        case .opening(let id), .listening(let id):
            guard !cancelled, let startedAt, now() - startedAt >= Self.repeatGap else { return [] }
            return end(id)
        case .finishing: return []
        }
    }

    func start(captured: TaskApp?) -> [TaskBarModel.Effect] {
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
        bar.notice = nil
        bar.voiceHint = nil
        // F185 (Rev 2 R14): set after the clear above, so the replace notice stays visible.
        if bar.decision == .replace { bar.notice = AppText.replaceNotice }
        return open(target.bundleID)
    }

    /// A fresh utterance: new id, nothing heard yet.
    func open(_ app: String) -> [TaskBarModel.Effect] {
        let id = ids.next()
        cancelled = false
        submitted = false
        ended = false
        heardWords = false
        previousHeard = nil
        disarmSettle()
        bar.heard = nil
        phase = .opening(id)
        startedAt = now()
        watch(PTTWatchdog.startWindow)
        listenApp = app
        return [.send(.listen(id: id, op: .start, app: app))]
    }

    /// Hands-free: after an utterance ended, the next one. The submit rule is checked at each submit, not here;
    /// the microphone is checked again (a refusal turns the mode off). The target never turns it off (human
    /// 2026-12-25: a task that failed or quit its app left listening off): an unusable one is recaptured from the
    /// frontmost app, else the last utterance's app is used; the submit checks the target again.
    func next() -> [TaskBarModel.Effect] {
        let quick = startedAt.map { now() - $0 < Self.quickEndSeconds } ?? true
        // an utterance this app cancelled itself (Housefly started talking, a card's question ended) is no sign of
        // a client that ends everything at once: it neither counts nor resets the run
        if !cancelled { quickEnds = quick && !heardWords && !submitted ? quickEnds + 1 : 0 }
        if quickEnds >= Self.maxQuickEnds {
            modeOff()
            hint(AppText.voiceFailed)
            return []
        }
        guard mic.status() == .granted else {
            modeOff()
            return show(AppText.microphoneOff, captured: bar.target)
        }
        firstOfMode = false
        if !bar.targetUsable { bar.recaptureVoiceTarget() }
        guard let app = (bar.targetUsable ? bar.target?.bundleID : nil) ?? listenApp ?? bar.target?.bundleID
        else {
            modeOff()
            hint(AppText.noTarget)
            return []
        }
        return open(app)
    }

    /// The second press (or "stop listening" said while an utterance is open): the mode ends; an utterance in
    /// progress is ended so what was heard so far is still classified and sent.
    func listeningOff() -> [TaskBarModel.Effect] {
        modeOff()
        turnedOff = true
        switch phase {
        case .opening(let id), .listening(let id):
            guard !cancelled else { return [] }
            return end(id)
        case .idle:
            hint(AppText.listeningOff)
            return []
        case .finishing: return []
        }
    }

    func modeOff() {
        disarmSettle()
        handsFree = false
        modeStartedAt = nil
        resumeOnReady = false
    }

    func hint(_ text: String) {
        bar.voiceHint = TaskBarModel.VoiceHint(text: text, until: now() + Self.hintSeconds)
    }

    /// A refusal at the press: the bar opens with its fixed line (it is too long for the caption).
    func show(_ line: String, captured: TaskApp?) -> [TaskBarModel.Effect] {
        let effects = bar.open(captured: captured)
        bar.notice = line
        return effects
    }

    func end(_ id: String) -> [TaskBarModel.Effect] {
        disarmSettle()
        ended = true
        phase = .finishing(id)
        return [.send(.listen(id: id, op: .end, app: nil))]
    }

    /// The Mac locked, its screens slept or it is going to sleep (general-agent.md § 6): listening goes off and
    /// stays off until the next press. The utterance in progress is cancelled: nothing half-heard is sent.
    public func systemSuspended() -> [TaskBarModel.Effect] {
        guard handsFree || activeID != nil else { return [] }
        modeOff()
        turnedOff = false
        hint(AppText.listeningOffLocked)
        return cancelActive()
    }

    /// Closing the bar while an utterance is active (Rev 2 R13): cancel it; its final is never submitted.
    /// Hands-free: the bar is not the switch (a "Try again" bar, a refusal's bar, or a Live submit closing it):
    /// only that utterance is cancelled; listening goes on with a fresh one.
    public func barClosed() -> [TaskBarModel.Effect] {
        cancelActive()
    }

    func cancelActive() -> [TaskBarModel.Effect] {
        guard let id = activeID, !cancelled else { return [] }
        cancelled = true
        if case .opening = phase { phase = .finishing(id) }
        if case .listening = phase { phase = .finishing(id) }
        return [.send(.listen(id: id, op: .cancel, app: nil))]
    }

    /// The host refused a `listen` line (no tree, or its outbox is full). Hands-free while the tree is being
    /// replaced (not ready): the next ready tree reopens the mic (PTTResume).
    public func sendFailed(_ message: AppChannelCodec.AppMessage) -> [TaskBarModel.Effect] {
        guard case .listen(let id, .start, _) = message, activeID == id else { return [] }
        if handsFree, awaitTree() { return [] }
        modeOff()
        finish(notice: AppText.busyRetry)
        return []
    }

    /// The tree is gone: its client (and its mic) with it. A Stop (`stopped`: the menu's, a spoken one, double
    /// Esc, the watchdog's) turns listening off (ADR 0068); any other end (a crash, a lost client, an error)
    /// keeps it on and the next ready tree reopens the mic (PTTResume).
    public func treeEnded(stopped: Bool = true) -> [TaskBarModel.Effect] {
        if stopped || !handsFree { modeOff() } else { resumeOnReady = true }
        unwatch()
        phase = .idle
        bar.heard = nil
        bar.voiceSince = nil
        return []
    }

    func finish(notice: String?) {
        unwatch()
        phase = .idle
        bar.heard = nil
        bar.voiceSince = nil
        guard let notice else { return }
        bar.notice = notice
        bar.voiceHint = TaskBarModel.VoiceHint(text: notice, until: now() + Self.hintSeconds)
    }

    // --- the watchdog (Rev 2 R6) ------------------------------------------------------------------------------

    func watch(_ seconds: Double) {
        unwatch()
        watchGeneration += 1
        let generation = watchGeneration
        watchdog = scheduler.after(seconds) { [weak self] in self?.expired(generation) }
    }

    func unwatch() {
        watchdog?.cancel()
        watchdog = nil
    }

    private func expired(_ generation: Int) {
        guard generation == watchGeneration, let id = activeID else { return }
        modeOff()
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

extension PTTModel {
    static func isTask(_ effect: TaskBarModel.Effect) -> Bool {
        if case .send(.task) = effect { return true }
        if case .send(.followUp) = effect { return true }
        return false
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
