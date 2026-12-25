import Foundation

/// Listening is a switch (general-agent.md § 6; human 2026-12-25: "if the agent fails at a task and stops, it
/// doesn't listen to me beyond that"). Only the user turns hands-free listening off: a second press, "stop
/// listening", a Stop (ADR 0068: the tree ends), the Mac locking or sleeping, or the microphone / Private mode
/// refusing. A task's end never does, whatever it was. The tree owns the client and its mic, so when a tree ends
/// without a Stop (a crash, a lost client, an error) listening stays on and the next ready tree reopens the mic;
/// a host that will not come back (it failed, another session holds it, the app quits) turns it off with a line.
extension PTTModel {
    /// The host's phase changed (the wiring forwards every snapshot): a tree being waited for is ready.
    public func hostChanged(_ phase: SessionHost.Phase) -> [TaskBarModel.Effect] {
        guard resumeOnReady, handsFree else { return [] }
        switch phase {
        case .ready, .working:
            guard activeID == nil else { return [] }
            resumeOnReady = false
            return next()
        case .starting, .stopping:
            return []
        case .failed, .otherSession, .quitting:
            modeOff()
            hint(AppText.listeningOff)
            return []
        }
    }

    /// The host refused a `listen{start}` because its tree is being replaced: wait for the next ready one
    /// (true), or false when the host is ready (a full outbox: the old refusal).
    func awaitTree() -> Bool {
        switch bar.phase {
        case .ready, .working: return false
        default: break
        }
        finish(notice: nil)
        resumeOnReady = true
        return true
    }
}
