/// F180 (contract Rev 2 R5): the task bar's side of `SessionHost`, kept out of SessionHost.swift (≤ 400 lines).
///
/// - `submit` sends one `task` on the current tree's channel, only while the host is `ready` or `working` (F185: a
///   task while working replaces the running one) and the tree is not stopping; it reports whether the line was
///   queued (a full outbox refuses it, and the bar says so).
/// - The host forwards every `progress`/`result` and each tree's end to `onTask` (`TaskEvent`), on its queue.
///   A tree that ends with a task pending is how the bar learns "stopped" or "ended before the task finished".
public enum TaskEvent: Sendable, Equatable {
    case brain(AppChannelCodec.BrainMessage)
    case treeEnded(AppChannelCodec.EndReason?, stopIssued: Bool)
}

/// What the task bar needs from the host (SessionHost in the app; a fake in tests).
public protocol TaskSubmitting: AnyObject {
    func submit(_ message: AppChannelCodec.AppMessage) -> Bool
}

extension SessionHost: TaskSubmitting {
    public func submit(_ message: AppChannelCodec.AppMessage) -> Bool {
        switch message {
        case .task, .followUp:  // F185: while working too (the brain replaces the running task)
            switch snapshot.phase {
            case .ready, .working: break
            default: return false
            }
        case .listen: break  // F102: the press already asked SubmitRule; end/cancel go whatever the phase
        case .speaking: break  // 1.15 (ADR 0086): Housefly's voice on/off, whatever the phase
        case .stop, .bye, .confirmView, .confirmReply: return false  // F153: the pop-up has its own path
        }
        guard let tree, !tree.gone, !tree.stopIssued, !tree.quitIssued, tree.ended == nil else {
            return false
        }
        return tree.channel.send(message)
    }
}
