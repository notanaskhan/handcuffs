/// F153 (contract § 1.4, Rev 2.1 R8; ADR 0053): what the host hands the pop-up, and the one way its lines go out.
public enum ConfirmEvent: Sendable, Equatable {
    case show(AppChannelCodec.ConfirmShow)
    case close(card: String, reason: AppChannelCodec.CloseReason)
    /// Every stop path, `ended`, a gone tree and quit: hide every card now, send nothing.
    case hideAll
}

extension SessionHost {
    /// A `confirm_view` / `confirm_reply` to the current tree, only while it runs and no stop or quit was issued.
    /// A refused send (no tree, stopping, a full outbox) is just dropped: the brain's own timeout cancels.
    @discardableResult public func sendConfirm(_ message: AppChannelCodec.AppMessage) -> Bool {
        switch message {
        case .confirmView, .confirmReply: break
        default: return false
        }
        guard let tree, !tree.gone, !tree.stopIssued, !tree.quitIssued, !quitting else { return false }
        return tree.channel.send(message)
    }
}
