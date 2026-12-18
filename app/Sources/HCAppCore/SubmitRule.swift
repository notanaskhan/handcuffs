/// F180 (contract § 0.5, test step 3): the one place that decides whether a task may be sent now. F185 changes
/// this function (a submit while working replaces the running task, launch.md L18); nothing else in the bar.
///
/// - F153: while a confirmation card is up nothing is sent, typed or spoken ("Answer the confirmation first."):
///   a "yes" can never reach a card this way. F185's replace rule comes after this check.
/// - No task pending: only `ready` sends; every other phase refuses with its fixed line.
/// - A task pending: never a second send. Before the brain said `working` the line is "Sending…"; while it
///   works, "Busy with a task"; back at `ready` without that task's result, the line points to Stop.
public enum SubmitRule {
    public enum Decision: Equatable, Sendable {
        case send
        case refuse(String)
    }

    public struct Pending: Equatable, Sendable {
        public let id: String
        public var sawWork: Bool

        public init(id: String, sawWork: Bool = false) {
            self.id = id
            self.sawWork = sawWork
        }
    }

    public static func decide(phase: SessionHost.Phase, pending: Pending?, cardUp: Bool = false) -> Decision {
        if cardUp { return .refuse(AppText.answerCardFirst) }  // F153: before F185's replace rule
        if let pending {
            if !pending.sawWork { return .refuse(AppText.sending) }
            return .refuse(phase == .ready ? AppText.waitingForLast : AppText.busy)
        }
        switch phase {
        case .ready: return .send
        case .starting: return .refuse(AppText.starting)
        case .working: return .refuse(AppText.busy)
        case .stopping: return .refuse(AppText.stopping)
        case .failed: return .refuse(AppText.brainNotRunning)
        case .otherSession: return .refuse(AppText.otherSession)
        case .quitting: return .refuse(AppText.quitting)
        }
    }
}
