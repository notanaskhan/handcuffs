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
public final class TaskBarModel {
    public enum Effect: Sendable, Equatable {
        case show
        case hide
        case focus
        case send(AppChannelCodec.AppMessage)
        case stop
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
    public private(set) var lines: [String] = []
    public private(set) var history = TaskHistory()
    public internal(set) var notice: String?
    /// F102: the mic indicator and the latest partial transcript (untrusted; shown sanitised), set by PTTModel.
    public internal(set) var voice: MicIndicator.State = .off
    public internal(set) var heard: String?
    /// F102: whether an utterance is open (PTTModel), and what closing the bar adds (its cancel).
    var voiceActive: () -> Bool = { false }
    /// F153: whether a confirmation card is up (ConfirmWiring); submits are refused while it is.
    public var cardUp: () -> Bool = { false }
    var onClose: (() -> [Effect])?

    public init(workspace: TaskWorkspace, ids: TaskIDSource, selfIDs: Set<String>) {
        self.workspace = workspace
        self.ids = ids
        self.selfIDs = selfIDs.union([TaskTarget.placeholderID])
    }

    // --- opening and closing ------------------------------------------------------------------------------

    /// The menu's "Type a task…" (with the frontmost app captured when the menu opened), or a fresh hotkey open.
    public func open(captured: TaskApp?) -> [Effect] {
        guard !isOpen else { return [.focus] }
        isOpen = true
        notice = nil
        target = TaskTarget.capture(captured, selfIDs: selfIDs)
        targets = TaskTarget.choices(workspace.running(), selfIDs: selfIDs)
        if let target, !targets.contains(target) { targets.insert(target, at: 0) }
        return [.show]
    }

    /// The shortcut: opens (capturing the target), refocuses an open bar that isn't key, closes a key one.
    /// The target is never recaptured while the bar stays open.
    public func hotkey(captured: TaskApp?, isKey: Bool) -> [Effect] {
        guard isOpen else { return open(captured: captured) }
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
    public func submitVoice(_ transcript: String) -> [Effect] {
        field = TaskInput.clean(transcript)  // security LOW L1: the field shows exactly what is sent
        return submit(text: field)
    }

    /// Whether the current target may get a task now (the full rule, as at submit).
    var targetUsable: Bool { TaskTarget.refusal(target, selfIDs: selfIDs, workspace: workspace) == nil }

    private func submit(text raw: String) -> [Effect] {
        if case .refuse(let line) = decision {
            notice = line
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
        guard let target else { return [] }
        let id = ids.next()
        pending = SubmitRule.Pending(id: id)
        lines = []
        notice = nil
        field = ""
        history.add(taskID: id, text: text, appName: target.name)
        return [.send(.task(id: id, text: text, app: target.bundleID))]
    }

    /// The host didn't queue the task (not ready any more, or its outbox was full).
    public func sendRefused() {
        guard let pending else { return }
        history.finish(taskID: pending.id, outcome: nil)
        self.pending = nil
        notice = AppText.busyRetry
    }

    public func stop() -> [Effect] { [.stop] }

    // --- from the host ------------------------------------------------------------------------------------

    public func snapshot(_ snapshot: SessionHost.Snapshot) {
        phase = snapshot.phase
        mode = snapshot.mode
        agentName = snapshot.agentName
        if case .working = snapshot.phase { pending?.sawWork = true }
    }

    public func task(_ event: TaskEvent) {
        switch event {
        case .brain(.progress(let p)):
            guard p.task == pending?.id, lines.count < Self.maxLines else { return }
            lines.append(TaskLines.progress(p))
        case .brain(.result(let r)):
            guard r.task == pending?.id else { return }
            lines.append(TaskLines.result(r, mode: mode))
            history.finish(taskID: r.task, outcome: r.outcome)
            pending = nil
        case .brain: break
        case .treeEnded(let reason, let stopIssued):
            guard let pending else { return }
            let stopped = stopIssued || reason == .stopped
            lines.append(stopped ? AppText.stopped : TaskLines.ended)
            history.finish(taskID: pending.id, outcome: stopped ? .stopped : nil)
            self.pending = nil
        }
    }
}
