import Foundation

/// Hands-free (human 2026-12-23): "it should start listening and acting just after my first press". The client's
/// silence-based pause end didn't fire live (fillers and room sound kept the audio from ever going quiet for
/// 1.2 s), so the app also ends an utterance once its words stop changing: what the recognizer heard is stable
/// for `settleSeconds` (`unfinishedSettleSeconds` when the words end mid-thought, "…and", "…then"). The end is
/// exactly the second press's `.end`, so the final transcript goes through the same classify → submit → gate
/// path; nothing new is authorised.
extension PTTModel {
    /// Words stable this long after speech: the utterance is done.
    public static let settleSeconds = 1.5
    /// …when the words so far end on a continuation word or a trailing comma/dash.
    public static let unfinishedSettleSeconds = 2.5
    /// Words that, last in the transcript, mean the sentence isn't finished yet.
    static let continuationWords: Set<String> = [
        "and", "then", "to", "the", "a", "an", "so", "but", "or", "also", "with", "for", "of", "in", "on",
        "at",
        "um", "uh", "like", "my", "your",
    ]

    /// A partial transcript arrived: (re)start the settle timer for this utterance (hands-free only).
    func armSettle(_ text: String, id: String) {
        guard handsFree, case .ok = TaskInput.check(text) else { return }
        settle?.cancel()
        settleGeneration += 1
        let generation = settleGeneration
        let wait = Self.unfinished(text) ? Self.unfinishedSettleSeconds : Self.settleSeconds
        settle = scheduler.after(wait) { [weak self] in self?.settled(generation, id: id) }
    }

    func disarmSettle() {
        settle?.cancel()
        settle = nil
        settleGeneration += 1
    }

    private func settled(_ generation: Int, id: String) {
        guard generation == settleGeneration, handsFree, !cancelled, !submitted, !ended, heardWords,
            case .listening(let active) = phase, active == id
        else { return }
        perform(end(id))
    }

    /// The words so far end mid-thought: a continuation word last, or a trailing comma, dash or ellipsis.
    static func unfinished(_ text: String) -> Bool {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if let last = trimmed.last, ",-–—…:".contains(last) { return true }
        guard let word = HandsFreeCommand.normalisedWords(trimmed).last else { return false }
        return continuationWords.contains(word)
    }
}
