/// F102 (contract Rev 2 R6): how long the app waits for the client's next report before it gives up on an
/// utterance. The deadline is re-armed on every report for the active id; on expiry the app sends
/// `listen{cancel}`, and `cancelGrace` later calls the menu's Stop (the tree ends, and the mic with it). The
/// indicator turns off only on a terminal report or when the tree is gone.
///
/// The numbers come from the client's `ListenConfig.voiceKey` (continuous listening, ADR 0068 amendment: cap
/// 120 s, backstop 122 s, finalize 3 s) plus a margin. HCAppCore can't import HCAudio (G-A1), so HCClientTests
/// pins them (PushToTalkReservedTests).
public enum PTTWatchdog {
    public static let margin = 3.0
    /// From the press until `mic{listening}` (a cold speech model can take seconds; batch B MB10 measures it).
    public static let startWindow = 10.0
    /// The client's cap on one utterance's audio: at it, what was heard is sent (`mic{max_duration}`).
    public static let capSeconds = 120.0
    /// The caption counts down over the cap's last seconds.
    public static let countdownSeconds = 10.0
    /// From `mic{listening}`: the backstop, the finalize timeout and the margin.
    public static let listeningWindow = 122.0 + 3.0 + margin
    /// From `mic{finishing}` or `mic{max_duration}`: the finalize timeout and the margin.
    public static let finishingWindow = 3.0 + margin
    /// After the cancel: then the Stop.
    public static let cancelGrace = 2.0
}
