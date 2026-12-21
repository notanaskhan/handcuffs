/// F180 (contract § 0.5, test step 3) and F185 (contract § 0.5, ADR 0051): the one place that decides whether a task
/// may be sent now, for typed and voice alike (`TaskBarModel.submit(text:)` and `PTTModel.press`).
///
/// - F153: while a confirmation card is up nothing is sent, typed or spoken ("Answer the confirmation first."):
///   a "yes" can never reach a card this way. This comes before F185's replace rule, so a card is never
///   cancelled by a typed or spoken replacement.
/// - `ready` or `working` with nothing pending: `.send` (while working, the brain replaces its task or accepts this
///   one if that task just ended).
/// - `ready` or `working` with a task pending (sent, result not seen): `.replace`. The bar sends the new task the
///   same way; the brain stops the pending one first (L18: a task cancel, not the global stop).
/// - Every other phase refuses with its fixed line, pending or not.
/// Nothing is sent unless every check after this one passes too, so a refusal never cancels the running task.
public enum SubmitRule {
    public enum Decision: Equatable, Sendable {
        case send
        case replace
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
        switch phase {
        case .ready, .working: return pending == nil ? .send : .replace
        case .starting: return .refuse(AppText.starting)
        case .stopping: return .refuse(AppText.stopping)
        case .failed: return .refuse(AppText.brainNotRunning)
        case .otherSession: return .refuse(AppText.otherSession)
        case .quitting: return .refuse(AppText.quitting)
        }
    }
}
