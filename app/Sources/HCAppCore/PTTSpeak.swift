import Foundation

/// v0.2 spoken answers (human 2026-12-24 voice suite: "tell me", "what's", "check" scenarios). When hands-free
/// listening is on and a task ends with an answer (app channel 1.13 `result.answer`), the app speaks it. The
/// microphone keeps running, so while Housefly speaks every transcript is dropped (`speaking`, PTTReports), and when
/// it stops the open utterance is cancelled so a fresh one starts: Housefly's own words never reach a command,
/// not even as the start of the next one. The answer is untrusted model text: spoken, shown, never a command.
extension PTTModel {
    /// The longest answer spoken (the panel shows the rest).
    public static let speakMax = 300

    /// The text to speak for this result, or nil (not hands-free, no answer, or not a done/partial result).
    public func answerToSpeak(_ r: AppChannelCodec.TaskResult) -> String? {
        guard handsFree else { return nil }
        if r.reason == .needsAnswer, let q = r.question {
            let text = AppText.sanitise(q, max: AppChannelCodec.questionMax)
            return text.isEmpty ? nil : text
        }
        guard r.outcome == .done || r.outcome == .partial, let text = TaskLines.answer(r) else { return nil }
        return String(text.prefix(Self.speakMax))
    }

    /// Speech started. Raw mic: every transcript is dropped until it ends. Echo cancelled (ADR 0083): the open
    /// utterance is cancelled so a fresh one hears only from here, and what it hears is judged against `text`
    /// (the user's words cut in; Housefly's own are dropped).
    @discardableResult
    public func speakingStarted(_ text: String = "", card: String? = nil) -> [TaskBarModel.Effect] {
        speaking = true
        armSpeechGuard(text)
        echo.question = card  // a card's question (PTTCard): it ends with this speech
        if let card, asked?.card == card { asked?.endedAt = nil }
        disarmSettle()
        bar.heard = nil
        echo.reply = ReplyEcho(text)
        echo.bargedID = nil
        echo.spanID = nil
        return echo.cancelled ? cancelActive() : []
    }

    /// Speech ended on its own (or a press cut it off). Raw mic: the utterance that heard it is cancelled and a
    /// 1 s grace follows; hands-free starts a fresh one. Echo cancelled: no grace and no cancel; Housefly's words are
    /// still recognised for `echoTail`.
    public func speakingEnded() -> [TaskBarModel.Effect] {
        guard speaking else { return [] }
        speaking = false
        let question = echo.question != nil
        questionEnded()
        if echo.cancelled {
            quietUntil = now()
            echo.tailUntil = now() + Self.echoTail
            return question ? cancelActive() : []  // B1: only a fresh utterance answers a question
        }
        quietUntil = now() + Self.echoGrace
        return cancelActive()
    }

    /// Barge-in, Phase A (ADR 0068 amendment 2026-12-24): a key press while Housefly speaks stops the speech at once
    /// and only that (listening stays on). The user cut it off, so there is no echo grace: what they say next
    /// counts. The open utterance (it heard Housefly's voice) is cancelled; a fresh one follows. Spoken barge-in
    /// needs the input to tell the user's voice from Housefly's echo: with echo cancellation it is PTTBargeIn's.
    public func bargeIn() -> [TaskBarModel.Effect] {
        guard speaking else { return [] }
        speaking = false
        quietUntil = now()
        questionEnded()
        hint(AppText.stoppedTalking)  // security pass MEDIUM (e): the first press only stops the speech
        return cancelActive()
    }

    /// How long after speech ends transcripts are still dropped (security pass MEDIUM: output latency, echo).
    public static let echoGrace = 1.0

    /// Human 2026-12-25: if the speaker never reports its end (a lost callback, no output device), `speaking`
    /// would drop every transcript for good. Past a generous bound for the text (well over its spoken length)
    /// the speech is cut off and ended as if it had finished, so listening goes on.
    public static func speechGuardSeconds(_ text: String) -> Double {
        5 + Double(text.count) / 8
    }

    func armSpeechGuard(_ text: String) {
        speechGuard?.cancel()
        speechGuardGeneration += 1
        let generation = speechGuardGeneration
        speechGuard = scheduler.after(Self.speechGuardSeconds(text)) { [weak self] in
            guard let self, generation == self.speechGuardGeneration, self.speaking else { return }
            self.stopSpeech?()
            self.perform(self.speakingEnded())
        }
    }

    func disarmSpeechGuard() {
        speechGuard?.cancel()
        speechGuard = nil
        speechGuardGeneration += 1
    }
}
