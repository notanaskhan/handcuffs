import Foundation

/// v0.2 spoken answers (human 2026-12-24 voice suite: "tell me", "what's", "check" scenarios). When hands-free
/// listening is on and a task ends with an answer (app channel 1.13 `result.answer`), the app speaks it. The
/// microphone keeps running, so while Atlas speaks every transcript is dropped (`speaking`, PTTReports), and when
/// it stops the open utterance is cancelled so a fresh one starts: Atlas's own words never reach a command,
/// not even as the start of the next one. The answer is untrusted model text: spoken, shown, never a command.
extension PTTModel {
    /// The longest answer spoken (the panel shows the rest).
    public static let speakMax = 300

    /// The text to speak for this result, or nil (not hands-free, no answer, or not a done/partial result).
    public func answerToSpeak(_ r: AppChannelCodec.TaskResult) -> String? {
        guard handsFree, r.outcome == .done || r.outcome == .partial, let text = TaskLines.answer(r) else {
            return nil
        }
        return String(text.prefix(Self.speakMax))
    }

    /// Speech started: drop every transcript until it ends.
    public func speakingStarted() {
        speaking = true
        disarmSettle()
        bar.heard = nil
    }

    /// Speech ended (or was cut off): the utterance that heard it is cancelled; hands-free starts a fresh one.
    public func speakingEnded() -> [TaskBarModel.Effect] {
        guard speaking else { return [] }
        speaking = false
        return cancelActive()
    }
}
