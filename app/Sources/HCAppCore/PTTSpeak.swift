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
        // ask_user: the next words answer the question
        askedAt = r.reason == .needsAnswer && r.question != nil ? now() : nil
        guard handsFree else { return nil }
        if r.reason == .needsAnswer, let q = r.question {
            let text = AppText.sanitise(q, max: AppChannelCodec.questionMax)
            return text.isEmpty ? nil : text
        }
        guard r.outcome == .done || r.outcome == .partial, let text = TaskLines.answer(r) else { return nil }
        return String(text.prefix(Self.speakMax))
    }

    /// How long after a question the next words count as its answer (no name needed; they carry the task).
    public static let answerWindow = 60.0

    /// The last task ended with a question and this utterance came within `answerWindow`.
    var answering: Bool {
        guard let asked = askedAt else { return false }
        return now() - asked < Self.answerWindow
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
        quietUntil = now() + Self.echoGrace
        return cancelActive()
    }

    /// How long after speech ends transcripts are still dropped (security pass MEDIUM: output latency, echo).
    public static let echoGrace = 1.0
}
