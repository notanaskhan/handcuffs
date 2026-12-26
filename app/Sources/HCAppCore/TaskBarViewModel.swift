/// F180 (contract § 3.2, G-T1): what the task bar panel shows, as plain strings and flags. Every string is
/// fixed text from `AppText` or an untrusted string passed through `AppText.sanitise` inside a template. The mode
/// line is read-only (no control). The only actions are the five below: there is no Live, arm or consent
/// element, and nothing here can approve anything.
public struct TaskBarViewModel: Sendable, Equatable {
    public enum Action: Sendable, Equatable {
        case submit
        case stop
        case close
        case chooseTarget(Int)
        case chooseHistory(Int)
    }

    public let placeholder: String
    public let field: String
    public let targetLine: String
    public let targetChoices: [String]
    public let selectedTarget: Int?
    public let modeLine: String
    public let submitTitle: String
    public let submitEnabled: Bool
    public let reason: String?
    public let notice: String?
    public let lines: [String]
    public let history: [String]
    public let stopTitle: String
    /// F102: "Listening…" / "Finishing…" and the sanitised partial transcript, or nil when the mic is off.
    public let voiceLine: String?

    public init(_ model: TaskBarModel) {
        placeholder = AppText.placeholder(agent: model.agentName)
        field = model.field
        targetLine = model.target.map { AppText.target($0.name) } ?? AppText.noTarget
        targetChoices = Self.choices(model.targets)
        selectedTarget = model.target.flatMap { model.targets.firstIndex(of: $0) }
        modeLine = model.mode == .live ? AppText.liveLine : AppText.rehearsalLine
        submitTitle = model.decision == .replace ? AppText.stopAndSend : AppText.submit
        switch model.decision {
        case .send:  // fix-actions: with no target the last task's app is used, while it still may be one
            submitEnabled = model.target != nil || model.usableLast != nil
            reason = model.target == nil && model.usableLast == nil ? AppText.noTarget : nil
        case .replace:  // F185: disclosed on the button and in the reason line
            submitEnabled = model.target != nil || model.usableLast != nil
            reason = model.target == nil && model.usableLast == nil ? AppText.noTarget : AppText.replaceHint
        case .refuse(let line):
            submitEnabled = false
            reason = line
        }
        notice = model.notice
        lines = model.lines
        history = model.history.entries.map(TaskHistory.row)
        stopTitle = AppText.stop
        voiceLine = MicIndicator.line(model.voice).map { line in
            model.heard.map { line + " " + AppText.sanitise($0, max: AppText.heardShown) } ?? line
        }
    }

    /// One title per target, in order. Two apps whose shown names collide are told apart by bundle id (the
    /// renderer tags items by index, but the user must still see which is which).
    static func choices(_ targets: [TaskApp]) -> [String] {
        let names = targets.map { AppText.sanitise($0.name) }
        var counts: [String: Int] = [:]
        for name in names { counts[name, default: 0] += 1 }
        return zip(names, targets).map { name, app in
            (counts[name] ?? 0) > 1 ? "\(name) (\(app.bundleID))" : name
        }
    }
}

/// Performs the model's effects: Stop goes to the one stop route the menu's Stop uses (I2); a `task` goes to the
/// host (a refusal goes back to the model); showing, hiding and focusing go to the panel.
public final class TaskBarDriver {
    public let model: TaskBarModel
    let stop: () -> Void
    weak var host: TaskSubmitting?
    let present: (TaskBarModel.Effect) -> Void
    /// F102: push-to-talk, told when the host refuses one of its `listen` lines.
    public weak var voice: PTTModel?
    /// Graphite: told about every message the host queued (the step panel starts on a sent `task`).
    public var onSent: (AppChannelCodec.AppMessage) -> Void = { _ in }
    /// ADR 0063 amendment: the bar's `.resumeLive` (the app routes it to the Live switch model).
    public var resumeLive: () -> Void = {}

    public init(
        model: TaskBarModel, stop: @escaping () -> Void, host: TaskSubmitting?,
        present: @escaping (TaskBarModel.Effect) -> Void
    ) {
        self.model = model
        self.stop = stop
        self.host = host
        self.present = present
    }

    public func perform(_ effects: [TaskBarModel.Effect]) {
        for effect in effects {
            switch effect {
            case .stop: stop()
            case .send(let message):
                guard host?.submit(message) != true else {
                    onSent(message)
                    continue
                }
                if case .listen = message {
                    perform(voice?.sendFailed(message) ?? [])
                } else if case .speaking = message {
                    continue  // 1.15: no tree to tell; nothing for the user to see
                } else {
                    model.sendRefused()
                }
            case .resumeLive: resumeLive()
            case .show, .showPassive, .hide, .focus: present(effect)
            }
        }
    }

    public func handle(_ action: TaskBarViewModel.Action) {
        switch action {
        case .submit: perform(model.submit())
        case .stop: perform(model.stop())
        case .close: perform(model.close())
        case .chooseTarget(let index): model.chooseTarget(index)
        case .chooseHistory(let index): model.chooseHistory(index)
        }
    }
}
