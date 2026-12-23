import AVFAudio
import Foundation

/// v0.2 spoken answers: AVSpeechSynthesizer with the system's default voice for the current language. `done`
/// runs on the main queue once the utterance finished or was cancelled.
/// https://developer.apple.com/documentation/avfaudio/avspeechsynthesizer
@MainActor
final class AnswerSpeaker: NSObject, AVSpeechSynthesizerDelegate {
    private let synth = AVSpeechSynthesizer()
    private var done: (() -> Void)?

    override init() {
        super.init()
        synth.delegate = self
    }

    func speak(_ text: String, done: @escaping () -> Void) {
        stop()
        self.done = done
        synth.speak(AVSpeechUtterance(string: text))
    }

    func stop() {
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
        finish()
    }

    private func finish() {
        let callback = done
        done = nil
        callback?()
    }

    nonisolated func speechSynthesizer(_ s: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        Task { @MainActor in self.finish() }
    }

    nonisolated func speechSynthesizer(_ s: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        Task { @MainActor in self.finish() }
    }
}
