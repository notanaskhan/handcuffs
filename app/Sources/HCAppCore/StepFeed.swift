/// Graphite (docs/design.md "Step panel", "Done + Undo", "Errors"): what the floating step panel shows for the
/// task the app sent, without AppKit. Confined to the main queue like the task bar. It reads the same events
/// the task bar does (only for the task id it was told about) and decides nothing about safety: it never sends,
/// stops or approves anything. Times are seconds on one monotonic clock (the wiring's scheduler).
public final class StepFeed {
    public enum Status: Sendable, Equatable {
        case done  // a finished step (grey check)
        case current  // the step happening now (spinner)
        case planned  // Rehearsal: what would happen (no spinner)
        case notAllowed  // the gate said no
        case unfinished  // the run stopped or failed during it
        case failed  // chrome-typing: the app couldn't do it (never a check)
    }

    public struct Step: Sendable, Equatable {
        public let text: String
        public let status: Status

        public init(text: String, status: Status) {
            self.text = text
            self.status = status
        }
    }

    public enum Ending: Sendable, Equatable {
        case done(summary: String, undo: Bool)
        case note(String)  // Rehearsal's plan, a partly finished run: fixed sentences
        case stopped
        case failed(HumanError)
    }

    /// How long each ending stays before the panel collapses (design: the Undo bar drains over 6 s).
    public static let doneSeconds = 6.0
    public static let noteSeconds = 8.0
    public static let stoppedSeconds = 4.0
    public static let errorSeconds = 12.0
    /// A step counts as "acting" (the Tile tilts) this long after its `acting` line.
    public static let actingSeconds = 1.2
    public static let maxSteps = 30

    public private(set) var taskID: String?
    public private(set) var task = ""
    public private(set) var appName: String?
    /// launch-live: the app the latest allowed step ran in (the task follows a launched app), else nil.
    public private(set) var currentApp: String?
    /// The task's own bundle id (launch-live: a launch line never names it).
    public private(set) var appBundle: String?
    public private(set) var steps: [Step] = []
    public private(set) var ending: Ending?
    public private(set) var endedAt: Double?
    public private(set) var lastActingAt: Double?
    /// interact: the last step that went through (an `acting` input step that settled without failing), the
    /// step that didn't go through after it, and the step still in flight. The failed ending says what
    /// worked and what didn't (HumanError.of), never "Nothing was done." after a step went through.
    public private(set) var worked: String?
    public private(set) var missed: String?
    private var inFlight: (step: Int, did: String?)?
    /// interact: the step number of the last line appended (a `failed` line replaces only its own step's line).
    private var lastStep: Int?
    /// Hidden early by the user (the panel's close), until the next task.
    public private(set) var dismissed = false
    /// The shown name for a bundle id (the running apps the wiring knows), or nil.
    let names: (String) -> String?

    public init(names: @escaping (String) -> String? = { _ in nil }) {
        self.names = names
    }

    /// A task left for the brain (the host queued it). Starts a fresh panel.
    public func started(id: String, text: String, appName: String?, appBundle: String? = nil) {
        taskID = id
        task = AppText.sanitise(text, max: 80)
        self.appName = appName
        self.appBundle = appBundle
        currentApp = nil
        steps = []
        worked = nil
        missed = nil
        inFlight = nil
        lastStep = nil
        ending = nil
        endedAt = nil
        lastActingAt = nil
        dismissed = false
    }

    public var running: Bool { taskID != nil && ending == nil }

    public func task(_ event: TaskEvent, mode: Mode, now: Double) {
        guard let id = taskID, ending == nil else { return }
        switch event {
        case .brain(.progress(let p)) where p.task == id:
            progress(p, now: now)
        case .brain(.result(let r)) where r.task == id:
            result(r, mode: mode, now: now)
        case .brain: break
        case .treeEnded(let reason, let stopIssued):
            settle(keepCurrent: true)
            end(stopIssued || reason == .stopped ? .stopped : .failed(.endedEarly), now: now)
        }
    }

    /// The menu's or the panel's Stop, or double Esc seen as a stopped tree: shown at once.
    public func stopped(now: Double) {
        guard running else { return }
        settle(keepCurrent: true)
        end(.stopped, now: now)
    }

    public func dismiss() { dismissed = true }

    /// Whether the panel is up now.
    public func visible(now: Double) -> Bool {
        guard taskID != nil, !dismissed else { return false }
        guard let endedAt, let ending else { return true }
        return now < endedAt + Self.seconds(ending)
    }

    /// When the panel will collapse (the wiring re-renders then), or nil while running.
    public var hideAt: Double? {
        guard let endedAt, let ending else { return nil }
        return endedAt + Self.seconds(ending)
    }

    public func acting(now: Double) -> Bool {
        guard running, let lastActingAt else { return false }
        return now - lastActingAt < Self.actingSeconds
    }

    static func seconds(_ ending: Ending) -> Double {
        switch ending {
        case .done: doneSeconds
        case .note: noteSeconds
        case .stopped: stoppedSeconds
        case .failed: errorSeconds
        }
    }

    /// vision-p2 (1.11): whether the last line is the transient "Paused" line (the next step line replaces it).
    private var pausedShown = false

    private func progress(_ p: AppChannelCodec.Progress, now: Double) {
        if p.kind == .paused {  // vision-p2: one transient status line, never a step and never a check
            guard !pausedShown else { return }
            if steps.count == Self.maxSteps { steps.removeFirst() }
            steps.append(Step(text: StepText.paused, status: .unfinished))
            pausedShown = true
            return
        }
        if pausedShown {
            if steps.last?.text == StepText.paused { steps.removeLast() }
            pausedShown = false
        }
        // launch-live: a launch names the app being opened (the brain sends its bundle id), never the task's own.
        let resolved = names(p.app)
        let app =
            p.verb == .launch ? (p.app == appBundle ? nil : resolved) : resolved ?? currentApp ?? appName
        if let app, p.kind != .denied { currentApp = app }
        let text = StepText.line(p, app: app)
        if p.kind == .failed {  // chrome-typing: the step that is current didn't go through
            if inFlight?.step == p.step { inFlight = nil }
            missed = StepText.missed(p, app: app)
            if let last = steps.last, last.status == .current, lastStep == p.step {
                steps[steps.count - 1] = Step(text: text, status: .failed)
            } else {  // interact: a step refused before it ran (the app moved on) is its own line
                settle(keepCurrent: false)
                if steps.count == Self.maxSteps { steps.removeFirst() }
                steps.append(Step(text: text, status: .failed))
                lastStep = p.step
            }
            return
        }
        settle(keepCurrent: false)
        if p.kind == .denied { missed = StepText.missed(p, app: app) }
        if p.kind == .acting, let did = StepText.did(p, app: app) { inFlight = (p.step, did) }
        lastStep = p.step
        let status: Status =
            switch p.kind {
            case .acting, .asking: .current
            case .wouldDo, .wouldAsk, .wouldHeadsUp: .planned
            case .denied: .notAllowed
            case .failed: .failed  // handled above
            case .paused: .unfinished  // handled above
            }
        if p.kind == .acting { lastActingAt = now }
        if steps.count == Self.maxSteps { steps.removeFirst() }
        steps.append(Step(text: text, status: status))
    }

    private func result(_ r: AppChannelCodec.TaskResult, mode: Mode, now: Double) {
        if pausedShown {  // vision-p2: the transient "Paused" line never outlives the run
            if steps.last?.text == StepText.paused { steps.removeLast() }
            pausedShown = false
        }
        switch r.outcome {
        case .done where mode == .live:
            settle(keepCurrent: false)
            // 1.13 (launch v0.1): the answer, when the model gave one, replaces the generic summary
            end(.done(summary: TaskLines.answer(r) ?? StepText.done(task: task), undo: false), now: now)
        case .done, .partial:
            settle(keepCurrent: false)
            end(.note(TaskLines.result(r, mode: mode)), now: now)
        case .stopped:
            settle(keepCurrent: true)
            end(r.reason == .replaced ? .note(AppText.replacedResult) : .stopped, now: now)
        case .cancelled, .failed:
            settle(keepCurrent: true)
            end(
                .failed(HumanError.of(r, app: currentApp ?? appName, worked: worked, missed: missed)),
                now: now)
        }
    }

    /// The step that was current becomes done (or stays as it was, unfinished, when the run stopped).
    private func settle(keepCurrent: Bool) {
        if !keepCurrent, let flight = inFlight {  // interact: it went through
            inFlight = nil
            if let did = flight.did {
                worked = did
                missed = nil
            }
        }
        guard let last = steps.last, last.status == .current else { return }
        steps[steps.count - 1] = Step(
            text: StepText.finished(last.text), status: keepCurrent ? .unfinished : .done)
    }

    private func end(_ ending: Ending, now: Double) {
        self.ending = ending
        endedAt = now
        lastActingAt = nil
    }
}
