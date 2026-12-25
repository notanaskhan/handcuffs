import Foundation

/// ADR 0083: spoken barge-in. While the client's mic cancels echo (`mic.echo == cancelled`), what is heard while
/// Housefly speaks is no longer blanket-dropped: each transcript's words beyond those already judged Housefly's own
/// (`ReplyEcho`) are judged; the user's words stop the speech at once (on the first such partial), listening goes
/// on, and the utterance is the next input under the usual rules (a follow-up, a new request, an answer). Housefly's
/// own words are never shown and are cut out of the final. With the raw mic (no echo cancellation, or it fell
/// back) PTTSpeak's guard stays: every transcript dropped while speaking, then a 1 s grace; a press still cuts in.
struct EchoGuard {
    /// The active mic's latest `listening` said echo cancellation is on.
    var cancelled = false
    /// The words Housefly is (or was last) speaking.
    var reply: ReplyEcho?
    /// Transcripts are still judged until then (the room's tail, output latency).
    var tailUntil: Double = 0
    /// The utterance whose first `spanUpTo` words were judged Housefly's own.
    var spanID: String?
    var spanUpTo = 0
    /// The utterance whose words stopped Housefly talking.
    var bargedID: String?
    /// The card whose question is being spoken (PTTCard).
    var question: String?
}

extension PTTModel {
    /// How long after Housefly stops (on its own) its words are still recognised as its own.
    public static let echoTail = 0.5

    enum EchoGate: Equatable {
        case drop
        case pass(String)
        case barge(String)
    }

    /// The client's `listening` report for the active id says whether its mic cancels echo. Security pass
    /// MEDIUM: a fallback to the raw mic while Housefly's words may still be in the room applies the raw guard at
    /// once: the utterance that heard them is cancelled and the 1 s grace runs (while speaking, the guard drops
    /// everything and `speakingEnded` does the rest).
    func echoReported(_ mic: AppChannelCodec.Mic) -> [TaskBarModel.Effect] {
        guard mic.state == .listening else { return [] }
        let was = echo.cancelled
        echo.cancelled = mic.echo == .cancelled
        guard was, !echo.cancelled, !speaking, now() < echo.tailUntil else { return [] }
        quietUntil = now() + Self.echoGrace
        echo.tailUntil = 0
        return cancelActive()
    }

    /// What to do with a transcript for the active utterance before any of the usual rules.
    func echoGate(_ heard: AppChannelCodec.Heard) -> EchoGate {
        if speaking && !echo.cancelled { return .drop }  // the raw mic hears Housefly: PTTSpeak's guard
        if now() < quietUntil { return .drop }
        guard echo.cancelled, let reply = echo.reply else { return .pass(heard.text) }
        let tokens = ReplyEcho.words(heard.text)
        var upTo = echo.spanID == heard.id ? echo.spanUpTo : 0
        if upTo > tokens.count { upTo = tokens.count }  // the recognizer revised the start
        let kept = ReplyEcho.strip(heard.text, from: 0, upTo: upTo)
        let judging = speaking || now() < echo.tailUntil
        guard judging, echo.bargedID != heard.id else { return .pass(kept) }
        switch reply.judge(Array(tokens.dropFirst(upTo))) {
        case .nothing:
            return speaking ? .drop : .pass(kept)  // after the speech only Housefly's own words are dropped
        case .echo:
            echo.spanID = heard.id
            echo.spanUpTo = tokens.count
            return .drop
        case .user:
            return speaking ? .barge(kept) : .pass(kept)
        }
    }

    /// The user's voice cut in: Housefly stops talking now; listening and this utterance go on (no grace: the
    /// user's words count).
    func voiceBargeIn(_ id: String) {
        speaking = false
        quietUntil = now()
        echo.tailUntil = now() + Self.echoTail
        echo.bargedID = id
        questionEnded()
        stopSpeech?()
    }

    /// The utterance whose words cut Housefly off was only "stop" / "cancel": that stopped the speech, nothing more.
    func onlyStoppedSpeech(_ id: String) -> Bool {
        guard echo.bargedID == id else { return false }
        hint(AppText.stoppedTalking)
        return true
    }
}
