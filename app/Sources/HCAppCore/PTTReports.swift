import Foundation

/// PTTModel's side of the brain's reports (`mic`, `heard`): the indicator, the end of each utterance (hands-free:
/// straight on to the next), and what a final transcript is (`HandsFreeCommand`). Split from PTTModel.swift for
/// size; the rules are in PTTModel's header.
extension PTTModel {
    // --- from the brain ---------------------------------------------------------------------------------------

    public func voice(_ message: AppChannelCodec.BrainMessage) -> [TaskBarModel.Effect] {
        switch message {
        case .mic(let mic): return report(mic)
        case .heard(let heard): return transcript(heard)
        default: return []
        }
    }

    func report(_ mic: AppChannelCodec.Mic) -> [TaskBarModel.Effect] {
        guard let id = activeID, mic.id == id else { return [] }
        switch mic.state {
        case .listening:
            bar.voiceCloud = mic.speech == .cloud  // ADR 0088: the caption's cloud mark
            let fellBack = echoReported(mic)  // ADR 0083: does this mic cancel echo
            if !fellBack.isEmpty { return fellBack }
            watch(PTTWatchdog.listeningWindow)
            if case .finishing = phase {
                // The client's start raced the key-up (or a bar close): say it again, so the mic closes.
                return [.send(.listen(id: id, op: cancelled ? .cancel : .end, app: nil))]
            }
            if case .opening = phase {
                phase = .listening(id)
                bar.voiceSince = now()
            }
        case .finishing, .maxDuration:
            phase = .finishing(id)  // the end of speech, or the cap: a second press sends nothing (S7)
            watch(PTTWatchdog.finishingWindow)
        case .refused:
            // the relay still held the last utterance: hands-free tries again (bounded by `maxQuickEnds`)
            if handsFree, !firstOfMode, mic.reason == .busy { return utteranceEnded(notice: nil) }
            let line = mic.reason.map(refusalLine) ?? AppText.voiceFailed
            modeOff()
            finish(notice: nil)
            return show(line, captured: bar.target)
        case .cancelled:  // Esc (the client's) or a closed bar say nothing; an end that caught nothing does
            return utteranceEnded(notice: submitted || !ended ? nil : nothingHeard)
        case .finished, .timedOut:
            return utteranceEnded(notice: submitted ? nil : nothingHeard)
        case .stopped:
            modeOff()
            finish(notice: submitted ? nil : AppText.stopped)
        case .speechFailed, .audioFailed:
            // hands-free: a fresh utterance (a fresh recognizer session); a mic that can't start at all ends
            // `maxQuickEnds` times at once and turns listening off with "didn't start"
            if handsFree { return utteranceEnded(notice: nil) }
            modeOff()
            finish(notice: submitted ? nil : AppText.voiceFailed)
        }
        return []
    }

    /// An utterance ended normally (a final, Esc, nothing heard). Hands-free: straight on to the next one, with
    /// no "didn't hear" line (silence is normal while listening). Turned off: "Listening off."
    func utteranceEnded(notice: String?) -> [TaskBarModel.Effect] {
        if handsFree {
            finish(notice: nil)
            return next()
        }
        if turnedOff {
            turnedOff = false
            finish(notice: nil)
            if bar.voiceHint.map({ now() >= $0.until }) ?? true { hint(AppText.listeningOff) }
            return []
        }
        finish(notice: notice)
        return []
    }

    func refusalLine(_ reason: AppChannelCodec.MicReason) -> String {
        switch reason {
        case .sttAssetsNotInstalled, .sttAssetsDownloading, .noClientVoice:
            speechHint?() ?? AppText.micRefused(reason)
        default: AppText.micRefused(reason)
        }
    }

    func transcript(_ heard: AppChannelCodec.Heard) -> [TaskBarModel.Effect] {
        guard let id = activeID, heard.id == id, !cancelled, !submitted else { return [] }
        // v0.2: Housefly's own spoken answer (and its echo just after) is never a command (PTTSpeak); ADR 0083: with
        // echo cancellation the user's words cut in (PTTBargeIn)
        let said: String
        switch echoGate(heard) {
        case .drop: return []
        case .pass(let text): said = text
        case .barge(let text):
            voiceBargeIn(id)
            said = text
        }
        guard heard.final else {
            bar.heard = said
            if case .ok = TaskInput.check(said) { heardWords = true }
            // The words changed: wait for them to settle (PTTSettle).
            if bar.heard != previousHeard { armSettle(said, id: id) }
            previousHeard = bar.heard
            return []
        }
        disarmSettle()
        submitted = true
        bar.heard = nil
        if let effects = cardAnswer(said) { return effects }  // ADR 0083: a card asked by voice comes first
        let text: String
        var follows: String?
        let running = bar.pending != nil
        switch HandsFreeCommand.classify(said, taskRunning: running, name: AgentName.current) {
        case .stopListening:
            return handsFree ? listeningOff() : []  // security LOW: never drop an `end` it may return
        case .stop:
            if onlyStoppedSpeech(id) { return [] }  // ADR 0083: "stop" over Housefly's voice stops the voice
            // The menu's own Stop, only while a task is pending; it ends the tree (and this mic with it).
            guard bar.pending != nil else {
                hint(AppText.nothingToStop)
                return []
            }
            modeOff()
            return [.stop]  // a spoken Stop ends the mode too (the tree and its mic end)
        case .ignore(let words):
            if words > 0 { hint(AppText.didNotCatch) }
            return []
        case .followUp(let cleaned):  // a task runs: everything said joins it (never a replacement)
            text = cleaned
            follows = bar.pending?.id
        case .task(let cleaned):
            text = cleaned
            // after a task ended (or asked a question) the next request carries it; the brain's carry window
            // (60 s) decides whether it still does
            follows = bar.lastEnded
        }
        guard addressedToHousefly(text, running) else { return [] }  // the § 6 seam: not for it, said nothing
        bar.recaptureVoiceTarget()
        switch TaskInput.check(text) {
        case .empty:
            bar.notice = nothingHeard
            return []
        case .tooLong:
            // A long dictation over the task limit: no window opens (general-agent.md § 9: one progress
            // display); the caption says so and the bar's field keeps the text for the menu's task bar.
            _ = bar.submitVoice(text)  // refused before anything is sent; the field keeps the text
            bar.notice = AppText.tooLong
            bar.voiceHint = TaskBarModel.VoiceHint(
                text: AppText.tooLong, until: now() + Self.pauseHintSeconds)
            return []
        case .ok: break
        }
        let effects = bar.submitVoice(text, follows: follows)
        if let line = bar.pauseNotice {  // ADR 0063 amendment: the bar is closed; the caption says it plainly
            bar.voiceHint = TaskBarModel.VoiceHint(text: line, until: now() + Self.pauseHintSeconds)
        } else if !effects.contains(where: Self.isTask), let line = bar.notice {
            hint(line)  // refused (a card up, starting…): the caption says why; nothing was sent
        }
        return effects
    }

    /// Nothing was heard: the mic was open and no words came ("Didn't hear anything."), or words the recognizer
    /// dropped (or the mic never opened).
    var nothingHeard: String {
        bar.voiceSince != nil && !heardWords ? AppText.didNotHear : AppText.didNotCatch
    }
}
