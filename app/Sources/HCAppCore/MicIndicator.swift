/// F102 (contract § 0.4; ADR 0043): what the app shows about the microphone. It is honest on the safe side:
/// `opening` from the press (before any reply), `listening` once the client says its engine runs,
/// `finishing` after the release or the cap, and `off` only on a terminal report for that utterance, a press
/// refused before anything was sent, or the tree being gone. No timer ever turns it off.
public enum MicIndicator {
    public enum State: Sendable, Equatable {
        case off
        case opening
        case listening
        case finishing
    }

    /// The bar's fixed line for a state (nil when off).
    public static func line(_ state: State) -> String? {
        switch state {
        case .off: nil
        case .opening, .listening: AppText.listening
        case .finishing: AppText.finishing
        }
    }
}
