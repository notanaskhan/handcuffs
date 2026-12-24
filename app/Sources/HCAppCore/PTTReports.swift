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
        // v0.2: Atlas's own spoken answer (and its echo just after) is never a command (PTTSpeak)
        guard !speaking, now() >= quietUntil else { return [] }
        guard let id = activeID, heard.id == id, !cancelled, !submitted else { return [] }
        guard heard.final else {
            bar.heard = heard.text
            if case .ok = TaskInput.check(heard.text) {
                heardWords = true
                if firstWordsAt == nil { firstWordsAt = now() }
            }
            // The words changed: wait for them to settle (PTTSettle).
            if bar.heard != previousHeard { armSettle(heard.text, id: id) }
            previousHeard = bar.heard
            return []
        }
        disarmSettle()
        submitted = true
        bar.heard = nil
        let text: String
        var follows: String?
        let continuing = continuing
        switch HandsFreeCommand.classify(
            heard.text, taskRunning: bar.pending != nil, continuing: continuing, name: AgentName.current)
        {
        case .stopListening:
            return handsFree ? listeningOff() : []  // security LOW: never drop an `end` it may return
        case .stop:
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
        case .needsName:
            hint(AppText.sayNameFirst(AgentName.current))
            return []
        case .continueTask(let cleaned):  // task stream: the same stretch goes on with the running task
            text = cleaned
            follows = bar.pending?.id
        case .task(let cleaned):
            text = cleaned
            // it just ended (or asked a question): carry it
            if continuing || answering, bar.pending == nil { follows = bar.lastEnded }
            askedAt = nil
        }
        bar.recaptureVoiceTarget()
        switch TaskInput.check(text) {
        case .empty:
            bar.notice = nothingHeard
            return []
        case .tooLong:
            // A long dictation over the task limit: the bar opens with it, to trim and send by hand.
            _ = bar.submitVoice(text)  // refused before anything is sent; the field keeps the text
            let opened = bar.open(captured: bar.target)
            bar.notice = AppText.tooLong
            return opened
        case .ok: break
        }
        let effects = bar.submitVoice(text, follows: follows)
        if effects.contains(where: Self.isTask) {
            lastCommandAt = now()
            lastFinalAt = now()
        }
        if let line = bar.pauseNotice {  // ADR 0063 amendment: the bar is closed; the caption says it plainly
            bar.voiceHint = TaskBarModel.VoiceHint(text: line, until: now() + Self.pauseHintSeconds)
        } else if !effects.contains(where: Self.isTask), let line = bar.notice {
            hint(line)  // refused (a card up, starting…): the caption says why; nothing was sent
        }
        return effects
    }

    /// Task stream: this utterance's words began within `continueGap` of the last command's final (hands-free
    /// only; a new press starts a new stretch).
    var continuing: Bool {
        guard handsFree, let last = lastFinalAt else { return false }
        return (firstWordsAt ?? now()) - last < Self.continueGap
    }

    /// Nothing was heard: the mic was open and no words came ("Didn't hear anything."), or words the recognizer
    /// dropped (or the mic never opened).
    var nothingHeard: String {
        bar.voiceSince != nil && !heardWords ? AppText.didNotHear : AppText.didNotCatch
    }
}
