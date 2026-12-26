/// F180 (contract § 3.1, Rev 2; ADR 0036): the task bar's state and rules, without AppKit. Confined to the main
/// queue like the host. Every event returns the effects to perform (`TaskBarDriver` performs them); nothing here
/// shows a window, sends a line or stops anything itself.
///
/// - Opening captures the target first (the caller passes the frontmost app it read before showing anything).
/// - Submitting: `SubmitRule` decides; the text is cleaned and checked; the target is re-checked; then exactly
///   one `task` with a fresh id. The pending id is set before the effect is returned, so a double submit sends one.
/// - Lines: only `progress`/`result` for the pending task id are shown, through fixed templates (`TaskLines`).
/// - A tree that ends with a task pending shows "Stopped." or "ended before the task finished", never a plan.
/// - Esc and losing focus only close the bar. Stop is an effect the driver routes to the menu's own Stop.
/// - There is no Live, arm or consent anything here: the mode is read-only, from the host's snapshot.
/// - F102: push-to-talk (PTTModel) submits a final transcript through `submitVoice`, the same private submit
///   as typing; a typed submit while the mic is open is refused ("Already listening."). Closing the bar tells
///   push-to-talk (`onClose`), which cancels an utterance in progress.
/// - F185 (ADR 0051): a submit while a task is pending is `.replace`: the new task goes out the same way and the
///   brain stops the old one first. The old id's `stopped/replaced` result is shown once ("Stopped: replaced by your
///   new task.") and its history row finished; a refused send puts the old task back as pending.
/// - ADR 0063 amendment: while the session's Live is paused (`LivePause`, read from the snapshot) a task is never
///   sent to Rehearsal silently. Secure typing on: refused with a plain line. Cause gone: refused too, with
///   `.resumeLive` (the switch model decides; the task isn't kept, so nothing runs later by surprise).
/// - Task stream (human 2026-12-24; app channel 1.12): a voice submit that `follows` the pending task is a
///   follow-up: a `task` with a fresh id and `follows`, through the same checks, that never replaces anything
///   (pending stays). Its id is kept in `following` until its result (the brain sends it just before the
///   pending task's); if the pending task's result comes first (the brain started the follow-up as a new
///   task), the newest follow-up becomes pending. One that `follows` the task that ended last goes out as a
///   new task with `follows`.
public final class TaskBarModel {
    public enum Effect: Sendable, Equatable {
        case show
        case showPassive  // F120: shown without the keyboard (Live is acting)
        case hide
        case focus
        case send(AppChannelCodec.AppMessage)
        case stop
        case resumeLive  // ADR 0063 amendment: ask the Live switch to turn a paused Live back on
    }

    public static let maxLines = 200

    let workspace: TaskWorkspace
    let ids: TaskIDSource
    let selfIDs: Set<String>

    public private(set) var isOpen = false
    public private(set) var field = ""
    public internal(set) var target: TaskApp?
    public internal(set) var targets: [TaskApp] = []
    public private(set) var phase: SessionHost.Phase = .starting
    public private(set) var mode: Mode = .rehearsal
    public private(set) var agentName: String?
    public private(set) var pending: SubmitRule.Pending?
    /// Task stream: follow-up ids sent for the pending task, oldest first, until their results.
    public private(set) var following: [String] = []
    /// Task stream: the task whose result came last (a follow-up just after the end carries it).
    public private(set) var lastEnded: String?
    private var followSent: String?  // the last send was this follow-up (a refused send takes only it back)
    /// F185: ids this bar replaced whose `stopped/replaced` result hasn't arrived yet (oldest first, at most
    /// `TaskHistory.capacity`): each one's result line is shown once and its history row finished.
    public private(set) var replacing: [String] = []
    public private(set) var lines: [String] = []
    public private(set) var history = TaskHistory()
    public internal(set) var notice: String?
    /// ADR 0063 amendment: the snapshot's Live pause, and the line the last submit was refused with for it.
    public private(set) var pause: LivePause?
    public private(set) var pauseNotice: String?
    /// F102: the mic indicator and the latest partial transcript (untrusted; shown sanitised), set by PTTModel.
    public internal(set) var voice: MicIndicator.State = .off
    public internal(set) var heard: String?
    /// Tap to start: a fixed end-of-listening line ("Didn't hear anything.") the caption shows until `until`
    /// (seconds of system uptime), since the bar stays closed while listening.
    public struct VoiceHint: Sendable, Equatable {
        public let text: String
        public let until: Double
    }
    public internal(set) var voiceHint: VoiceHint?
    /// Continuous listening: when `mic{listening}` arrived (seconds of system uptime), for the cap's countdown.
    public internal(set) var voiceSince: Double?
    /// ADR 0088: the open utterance's audio also goes to the cloud (`mic.speech == cloud`): the caption marks it.
    public internal(set) var voiceCloud = false
    /// F102: whether an utterance is open (PTTModel), and what closing the bar adds (its cancel).
    var voiceActive: () -> Bool = { false }
    /// F153: whether a confirmation card is up (ConfirmWiring); submits are refused while it is.
    public var cardUp: () -> Bool = { false }
    var onClose: (() -> [Effect])?
    /// F185: the last replacement (the replaced pending task, the new id), so a refused send can undo it.
    private var replacedBy: (SubmitRule.Pending, String)?
    /// fix-actions: the app the last task went to (a bar opened over handcuffs or a denied app falls back to it).
    public private(set) var lastSent: TaskApp?
    /// fix-actions: a task submitted while the brain was starting, sent once it is ready (the first click no
    /// longer just says "Starting…" and drops it).
    public private(set) var queued: String?
    /// The app the queued task goes to, captured when it was queued (never whatever is in front later).
    public private(set) var queuedTarget: TaskApp?
    private var picked = false

    public init(workspace: TaskWorkspace, ids: TaskIDSource, selfIDs: Set<String>) {
        self.workspace = workspace
        self.ids = ids
        self.selfIDs = selfIDs.union([TaskTarget.placeholderID])
    }

    // --- opening and closing ------------------------------------------------------------------------------

    /// The menu's "Type a task…" (with the frontmost app captured when the menu opened), or a fresh hotkey open.
    public func open(captured: TaskApp?) -> [Effect] {
        guard !isOpen else { return keyAllowed ? [.focus] : [] }
        isOpen = true
        picked = false
        notice = keyAllowed ? nil : AppText.liveActingBar
        target = TaskTarget.capture(captured, selfIDs: selfIDs) ?? usableLast
        targets = TaskTarget.choices(workspace.running(), selfIDs: selfIDs)
        if let target, !targets.contains(target) { targets.insert(target, at: 0) }
        return keyAllowed ? [.show] : [.showPassive]
    }

    /// Tap to start: the target captured exactly as `open` does, without showing the bar (the caption is the UI
    /// while listening). An open bar keeps its target (it is never recaptured while open).
    func prepareVoice(captured: TaskApp?) {
        guard !isOpen else { return }
        target = TaskTarget.capture(captured, selfIDs: selfIDs) ?? usableLast
        targets = TaskTarget.choices(workspace.running(), selfIDs: selfIDs)
        if let target, !targets.contains(target) { targets.insert(target, at: 0) }
    }

    /// Hands-free (ADR 0068 amendment 2026-12-23): when a spoken command ends, the frontmost app becomes the
    /// target (the user may have switched apps since listening began). Kept when the frontmost can't be a target
    /// (handcuffs itself, a denied app); an open bar keeps its own. The target is a hint, never authority.
    func recaptureVoiceTarget() {
        guard !isOpen, let fresh = TaskTarget.capture(workspace.frontmost(), selfIDs: selfIDs) else { return }
        prepareVoice(captured: fresh)
    }

    /// F120 (contract Rev 1 E1): the bar never holds the keyboard while Live is acting.
    public var keyAllowed: Bool {
        guard mode == .live, case .working = phase else { return true }
        return false
    }

    /// F120: when Live starts acting while the bar is key, the bar closes (the target keeps the keyboard).
    public func yieldKey(isKey: Bool) -> [Effect] {
        keyAllowed || !isKey ? [] : close()
    }

    /// The shortcut: opens (capturing the target), refocuses an open bar that isn't key, closes a key one.
    /// The target is never recaptured while the bar stays open.
    public func hotkey(captured: TaskApp?, isKey: Bool) -> [Effect] {
        guard isOpen else { return open(captured: captured) }
        guard keyAllowed else { return [] }  // F120: never `.focus` while Live is acting
        return isKey ? close() : [.focus]
    }

    public func escape() -> [Effect] { close() }

    public func close() -> [Effect] {
        guard isOpen else { return [] }
        isOpen = false
        return [.hide] + (onClose?() ?? [])
    }

    // --- editing ------------------------------------------------------------------------------------------

    public func edit(_ text: String) { field = text }

    public func chooseTarget(_ index: Int) {
        target = targets.indices.contains(index) ? targets[index] : nil
        picked = true  // the user's own choice: never swapped for another app at submit
    }

    /// Refills the field; never submits.
    public func chooseHistory(_ index: Int) {
        guard history.entries.indices.contains(index) else { return }
        field = history.entries[index].text
    }

    // --- submitting ---------------------------------------------------------------------------------------

    public var decision: SubmitRule.Decision {
        SubmitRule.decide(phase: phase, pending: pending, cardUp: cardUp())
    }

    /// Typed: the field. Refused while push-to-talk has an utterance open (Rev 2 R11a).
    public func submit() -> [Effect] {
        if voiceActive() {
            notice = AppText.alreadyListening
            return []
        }
        return submit(text: field)
    }

    /// F102: a final transcript. It replaces the field (the bar shows what is sent, and keeps it if refused),
    /// then goes through the same submit as typing (Rev 3 S2: never refused for the open utterance itself).
    public func submitVoice(_ transcript: String, follows: String? = nil) -> [Effect] {
        field = TaskInput.clean(transcript)  // security LOW L1: the field shows exactly what is sent
        return submit(text: field, follows: follows)
    }

    /// fix-actions: the last task's app while it may still be a target (else nil).
    var usableLast: TaskApp? {
        lastSent.flatMap { TaskTarget.refusal($0, selfIDs: selfIDs, workspace: workspace) == nil ? $0 : nil }
    }

    /// fix-actions: the brain is ready again: a task queued while it was starting goes out now.
    public func flushQueued() -> [Effect] {
        guard let text = queued else { return [] }
        switch phase {
        case .ready, .working:
            queued = nil
            target = queuedTarget  // the app shown when it was queued; the full rule runs again at submit
            picked = true
            queuedTarget = nil
            return submit(text: text)
        case .starting: return []
        default:
            queued = nil
            queuedTarget = nil
            return []
        }
    }

    /// Whether the current target may get a task now (the full rule, as at submit).
    var targetUsable: Bool { TaskTarget.refusal(target, selfIDs: selfIDs, workspace: workspace) == nil }

    private func submit(text raw: String, follows: String? = nil) -> [Effect] {
        pauseNotice = nil
        let decided = decision
        if case .refuse(let line) = decided {
            notice = line
            if phase == .starting, follows == nil, let target, case .ok(let cleaned) = TaskInput.check(raw) {
                queued = cleaned  // fix-actions: sent by `flushQueued` once the brain is ready, to this app
                queuedTarget = target
                notice = AppText.queuedUntilReady
            }
            return []
        }
        // fix-actions: opened over handcuffs or a denied app: the front app now, else the last task's app. It is
        // shown first and sent on the next submit (security review: never sent to an app the bar didn't show).
        if target == nil, !picked,
            let found = TaskTarget.capture(workspace.frontmost(), selfIDs: selfIDs) ?? usableLast
        {
            target = found
            if !targets.contains(found) { targets.insert(found, at: 0) }
            notice = AppText.confirmTarget(found.name)
            return []
        }
        let text: String
        switch TaskInput.check(raw) {
        case .empty: return []
        case .tooLong:
            notice = AppText.tooLong
            return []
        case .ok(let cleaned): text = cleaned
        }
        switch TaskTarget.refusal(target, selfIDs: selfIDs, workspace: workspace) {
        case .notAllowed?:
            notice = AppText.noTarget
            return []
        case .gone?:
            notice = AppText.targetGone
            return []
        case nil: break
        }
        if let pause {
            notice = pause == .secureTyping ? AppText.livePausedTask : AppText.liveResumingTask
            pauseNotice = notice
            return pause == .resumable ? [.resumeLive] : []
        }
        guard let target else { return [] }
        let id = ids.next()
        followSent = nil
        if let follows, follows == pending?.id {  // task stream: joins the pending task, replaces nothing
            following.append(id)
            followSent = id
            notice = nil
            field = ""
            history.add(taskID: id, text: text, appName: target.name)
            return [.send(.followUp(id: id, text: text, app: target.bundleID, follows: follows))]
        }
        // Task stream: it follows the task that just ended: a new task that carries it.
        let carried = follows.flatMap { pending == nil && $0 == lastEnded ? $0 : nil }
        if decided == .replace, let replaced = pending {  // F185: shown once its `stopped/replaced` arrives
            replacedBy = (replaced, id)
            replacing.append(replaced.id)
            if replacing.count > TaskHistory.capacity {
                for old in replacing.prefix(replacing.count - TaskHistory.capacity) {
                    history.finish(taskID: old, outcome: .stopped)
                }
                replacing.removeFirst(replacing.count - TaskHistory.capacity)
            }
        } else {
            replacedBy = nil
        }
        pending = SubmitRule.Pending(id: id)
        lastSent = target
        lines = []
        notice = nil
        field = ""
        history.add(taskID: id, text: text, appName: target.name)
        let message: AppChannelCodec.AppMessage =
            if let carried {
                .followUp(id: id, text: text, app: target.bundleID, follows: carried)
            } else {
                .task(id: id, text: text, app: target.bundleID)
            }
        let sent: [Effect] = [.send(message)]
        return mode == .live ? sent + close() : sent  // F120: a Live task never starts under a key bar
    }

    /// The host didn't queue the task (not ready any more, or its outbox was full).
    /// F185: a refused replacement never reached the brain, so the task it would have replaced is still pending.
    public func sendRefused() {
        if let id = followSent {  // task stream: only the follow-up is taken back; the pending task runs on
            followSent = nil
            following.removeAll { $0 == id }
            history.finish(taskID: id, outcome: nil)
            notice = AppText.busyRetry
            return
        }
        guard let pending else { return }
        history.finish(taskID: pending.id, outcome: nil)
        self.pending = nil
        if let (replaced, by) = replacedBy, by == pending.id {
            self.pending = replaced
            replacing.removeAll { $0 == replaced.id }
        }
        replacedBy = nil
        notice = AppText.busyRetry
    }

    public func stop() -> [Effect] { [.stop] }

    // --- from the host ------------------------------------------------------------------------------------

    public func snapshot(_ snapshot: SessionHost.Snapshot) {
        phase = snapshot.phase
        mode = snapshot.mode
        agentName = snapshot.agentName
        pause = snapshot.livePause
        if case .working = snapshot.phase { pending?.sawWork = true }
    }

    public func task(_ event: TaskEvent) {
        switch event {
        case .brain(.progress(let p)):
            guard p.task == pending?.id, lines.count < Self.maxLines else { return }
            lines.append(TaskLines.progress(p))
        case .brain(.result(let r)) where replacing.contains(r.task):  // F185: once, then forgotten
            replacing.removeAll { $0 == r.task }
            if lines.count < Self.maxLines { lines.append(TaskLines.result(r, mode: mode, agent: agentName)) }
            history.finish(taskID: r.task, outcome: r.outcome)
        case .brain(.result(let r)) where following.contains(r.task) && r.task != pending?.id:
            following.removeAll { $0 == r.task }  // task stream: a follow-up shares its task's result
            history.finish(taskID: r.task, outcome: r.outcome)
        case .brain(.result(let r)):
            guard r.task == pending?.id else { return }
            lines.append(TaskLines.result(r, mode: mode, agent: agentName))
            history.finish(taskID: r.task, outcome: r.outcome)
            pending = nil
            replacedBy = nil
            lastEnded = r.task
            following.removeAll { $0 == r.task }
            // The brain started the follow-up as a new task (it came after the end).
            if let newest = following.popLast() {
                pending = SubmitRule.Pending(id: newest)
            }
        case .brain: break
        case .treeEnded(let reason, let stopIssued):
            for replaced in replacing + following { history.finish(taskID: replaced, outcome: .stopped) }
            replacing = []
            following = []
            lastEnded = nil
            replacedBy = nil
            guard let pending else { return }
            let stopped = stopIssued || reason == .stopped
            lines.append(stopped ? AppText.stopped : TaskLines.ended)
            history.finish(taskID: pending.id, outcome: stopped ? .stopped : nil)
            self.pending = nil
        }
    }
}
