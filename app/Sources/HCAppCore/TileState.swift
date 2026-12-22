/// Graphite (docs/design.md "Character: Tile, per state"): the menu-bar character's seven states, and the one
/// rule that picks a state from signals the app already has. State is told by shape; the only colour is the
/// needs-you badge. Nothing here changes what the agent may do: it only reads.
public enum TileState: String, Sendable, Equatable, CaseIterable {
    case idle, listening, thinking, acting, needsYou, done, stopped

    /// Fixed accessibility text per state (the status item's label adds the mode).
    public var spoken: String {
        switch self {
        case .idle: "idle"
        case .listening: "listening"
        case .thinking: "thinking"
        case .acting: "acting"
        case .needsYou: "needs you"
        case .done: "done"
        case .stopped: "stopped"
        }
    }

    /// Priority, highest first: the mic (the user is talking), a card waiting for the user, a stop in
    /// progress, then the task's own progress (acting right after an `acting` step, thinking otherwise), a
    /// fresh ending (done or stopped, until the step panel collapses), else idle.
    public static func of(
        phase: SessionHost.Phase, mic: MicIndicator.State, cardUp: Bool, feed: StepFeed?, now: Double
    ) -> TileState {
        if mic != .off { return .listening }
        if cardUp { return .needsYou }
        if phase == .stopping { return .stopped }
        if let feed {
            if feed.running { return feed.acting(now: now) ? .acting : .thinking }
            if let ending = feed.ending, let hideAt = feed.hideAt, now < hideAt {
                switch ending {
                case .done: return .done
                case .stopped: return .stopped
                case .note, .failed: break
                }
            }
        }
        if case .working = phase { return .thinking }
        return .idle
    }
}

/// Graphite "Caption": what the live caption shows while listening (tap to start), then briefly a fixed
/// end-of-listening line (`TaskBarModel.VoiceHint`). The transcript is untrusted
/// (it is what the user said, as heard) and is shown sanitised, its tail only, in one line.
public struct Caption: Sendable, Equatable {
    public static let shownTail = 64

    public let text: String
    public let hasWords: Bool

    /// With the mic off: the hint until it expires, else nil (the caption leaves).
    public init?(mic: MicIndicator.State, heard: String?, hint: TaskBarModel.VoiceHint?, now: Double) {
        guard mic == .off else {
            self.init(mic: mic, heard: heard)
            return
        }
        guard let hint, now < hint.until else { return nil }
        self.init(text: AppText.sanitise(hint.text, max: 400), hasWords: false)
    }

    init(text: String, hasWords: Bool) {
        self.text = text
        self.hasWords = hasWords
    }

    /// Nil when the mic is off (the caption leaves).
    public init?(mic: MicIndicator.State, heard: String?) {
        guard mic != .off else { return nil }
        if let heard, !heard.isEmpty, case let shown = AppText.sanitise(heard, max: 400), shown != "?" {
            text = shown.count > Self.shownTail ? "…" + String(shown.suffix(Self.shownTail)) : shown
            hasWords = true
        } else {
            text = mic == .finishing ? AppText.finishing : StepText.listening
            hasWords = false
        }
    }
}
