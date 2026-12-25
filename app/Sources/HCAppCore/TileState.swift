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

/// Graphite "Caption": what the live caption shows while listening (tap to start, continuous), then briefly a
/// fixed end-of-listening line (`TaskBarModel.VoiceHint`). The transcript is untrusted (it is what the user said,
/// as heard): shown sanitised (controls and bidi dropped), its newest `shownTail` characters only. `prompt` is the
/// fixed second line: which key sends and that Esc cancels, then the cap's countdown.
public struct Caption: Sendable, Equatable {
    public static let shownTail = 140

    public let text: String
    public let hasWords: Bool
    public let prompt: String?

    /// With the mic off: the hint until it expires, else nil (the caption leaves). `key` is the voice key's title
    /// ("⌃⌥V"; empty when none), `since` when listening began (same clock as `now`).
    public init?(
        mic: MicIndicator.State, heard: String?, hint: TaskBarModel.VoiceHint?, now: Double, key: String = "",
        since: Double? = nil, cloud: Bool = false
    ) {
        guard mic == .off else {
            self.init(mic: mic, heard: heard, key: key, since: since, now: now, cloud: cloud)
            // Hands-free: a fixed line ("Nothing to stop.") shows while listening until words come or it expires.
            if !hasWords, let hint, now < hint.until {
                self = Caption(
                    text: AppText.sanitise(hint.text, max: 400), hasWords: false, prompt: prompt ?? text)
            }
            return
        }
        guard let hint, now < hint.until else { return nil }
        self.init(text: AppText.sanitise(hint.text, max: 400), hasWords: false, prompt: nil)
    }

    init(text: String, hasWords: Bool, prompt: String?) {
        self.text = text
        self.hasWords = hasWords
        self.prompt = prompt
    }

    /// Nil when the mic is off (the caption leaves).
    public init?(
        mic: MicIndicator.State, heard: String?, key: String = "", since: Double? = nil, now: Double = 0,
        cloud: Bool = false
    ) {
        guard mic != .off else { return nil }
        // ADR 0088 security pass: a mark while this utterance's audio also goes to the cloud provider
        let listening =
            AppText.listeningPrompt(key: key) + (cloud ? " \u{00B7} " + AppText.speechCloudMark : "")
        var prompt: String? = nil
        if mic == .listening {
            prompt = listening
            if let since, case let left = PTTWatchdog.capSeconds - (now - since),
                left <= PTTWatchdog.countdownSeconds
            {
                prompt = AppText.sendingIn(seconds: max(1, Int(left.rounded(.up))), key: key)
            }
        }
        // The whole transcript is sanitised first (it is at most 4000 scalars), so the tail is never cut away.
        if let heard, !heard.isEmpty, case let shown = AppText.sanitise(heard, max: Self.sanitiseMax),
            shown != "?"
        {
            text = shown.count > Self.shownTail ? "…" + String(shown.suffix(Self.shownTail)) : shown
            hasWords = true
            self.prompt = prompt
        } else {
            switch mic {
            case .finishing: text = AppText.finishing
            case .listening: text = listening
            default: text = StepText.listening
            }
            hasWords = false
            self.prompt = prompt == listening ? nil : prompt
        }
    }

    static let sanitiseMax = 8192
}
