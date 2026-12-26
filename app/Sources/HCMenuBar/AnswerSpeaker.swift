import AVFAudio
import Foundation

/// v0.2 spoken answers: AVSpeechSynthesizer with the system's default voice for the current language. `done`
/// runs on the main queue once, when *its own* utterance finished or was cancelled (security pass HIGH: a new
/// answer replaces the old one's `done` without running it, and a late callback for an old utterance is
/// ignored, so the "speaking" guard never drops while Housefly is still talking).
/// https://developer.apple.com/documentation/avfaudio/avspeechsynthesizer ·
/// https://developer.apple.com/documentation/avfaudio/avspeechsynthesizer/stopspeaking(at:) (`.immediate`
/// cancels speech and empties the queue; checked 2026-12-24, ADR 0083)
@MainActor
final class AnswerSpeaker: NSObject, AVSpeechSynthesizerDelegate {
    private let synth = AVSpeechSynthesizer()
    private var current: (utterance: ObjectIdentifier, done: () -> Void)?

    override init() {
        super.init()
        synth.delegate = self
    }

    func speak(_ text: String, done: @escaping () -> Void) {
        let utterance = AVSpeechUtterance(string: text)
        current = (ObjectIdentifier(utterance), done)  // the old done is dropped, not run: speaking goes on
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
        synth.speak(utterance)
    }

    /// Stops speech now and runs the current `done` (a press, the tree ending).
    func stop() {
        let ending = current
        current = nil
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
        ending?.done()
    }

    /// ADR 0083: the user's voice cut in. Speech stops now; `done` is not run (the model already ended it).
    func cutOff() {
        current = nil
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
    }

    private func ended(_ utterance: ObjectIdentifier) {
        guard let now = current, now.utterance == utterance else { return }  // an old utterance's callback
        current = nil
        now.done()
    }

    nonisolated func speechSynthesizer(_ s: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        let id = ObjectIdentifier(utterance)
        Task { @MainActor in self.ended(id) }
    }

    nonisolated func speechSynthesizer(_ s: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        let id = ObjectIdentifier(utterance)
        Task { @MainActor in self.ended(id) }
    }
}
