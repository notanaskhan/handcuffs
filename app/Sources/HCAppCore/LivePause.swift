/// ADR 0063 amendment (human 2026-12-22): a Live session that is in Rehearsal only for now.
///
/// The launch's (or the switch's) Live was refused for a reason that passes: the stop gesture couldn't be
/// watched (`stop_gesture`, most often Secure Event Input on in another app) or Live was briefly unavailable.
/// Accessibility missing (`not_trusted`) is never a pause, and neither is a Rehearsal the user chose in the panel.
///
/// - `secureTyping`: some app has Secure Event Input on (read by the app at each publish, the same system-wide
///   switch the client's stop tap checks). Esc twice can't be seen, so Live stays off; the menu and a submitted
///   task say so.
/// - `resumable`: the cause is gone. The current Rehearsal tree is ready and reports nothing keeping Live off
///   (the brain re-reports its tap mirror on every change), and secure typing is off. The switch model then asks
///   for Live again through its own grant (`LiveSwitchModel.autoResume` / `resumeForTask`); the brain still
///   decides whether Live may start (healthy stop tap, Accessibility).
public enum LivePause: Sendable, Equatable {
    case secureTyping
    case resumable
}

extension SessionHost.Snapshot {
    /// Nil unless this is a paused Live session (see `LivePause`).
    public var livePause: LivePause? {
        guard mode == .rehearsal, !liveRequested, !rehearsalChosen, let refused = liveRefused,
            refused != .notTrusted
        else { return nil }
        if secureTyping { return .secureTyping }
        return phase == .ready && liveBlock == nil ? .resumable : nil
    }
}
