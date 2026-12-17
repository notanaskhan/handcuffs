import Foundation
import HCProtocol

/// The controller's internals: chunks, results, the final, and every way an utterance closes.
extension ListenController {
    // MARK: - Starting

    func refuse(_ refusal: ListenRefusal) -> ListenStatus {
        let status = ListenStatus.refused(refusal)
        onStatus(status)
        return status
    }

    /// A refusal after `starting` was taken: back to idle, no span (nothing ran).
    func abandon(_ utterance: Utterance, _ refusal: ListenRefusal) -> ListenStatus {
        lock.withLock {
            if current === utterance {
                current = nil
                phase = .idle
            }
        }
        return refuse(refusal)
    }

    /// After an await in `begin`: a stop or a cancel/end/stopNow that ran meanwhile wins.
    func abortIfNeeded(_ utterance: Utterance, session: (any SpeechSession)?) async -> ListenStatus? {
        let abort: Abort? = lock.withLock {
            let reason: Abort? = isStopped() ? .stopped : utterance.abort
            guard let reason else { return nil }
            if current === utterance {
                current = nil
                phase = .idle
            }
            return reason
        }
        guard let abort else { return nil }
        if let session { await session.cancel() }
        let (status, outcome) = Self.closing(abort)
        onStatus(status)
        onSpan(span(utterance, outcome))
        return status
    }

    static func closing(_ abort: Abort) -> (ListenStatus, ListenOutcome) {
        switch abort {
        case .cancelled: (.cancelled, .cancelled)
        case .stopped: (.stopped, .stopped)
        case .audioFailed(let code): (.audioFailed(code: code), .audioFailed)
        case .speechFailed(let code): (.speechFailed(code: code), .speechFailed)
        }
    }

    /// Under the lock, for an utterance still `starting`: record why it must not start (a stop wins).
    func markAbortLocked(_ utterance: Utterance, _ abort: Abort) {
        if utterance.abort != .stopped { utterance.abort = abort }
    }

    // MARK: - Finishing and closing

    /// Under the lock: listening → finishing, with the commit status still to report. Returns the session
    /// to finish.
    func beginFinishingLocked(_ status: ListenStatus) -> (session: any SpeechSession, gen: Int)? {
        guard phase == .listening, let utterance = current, let session = utterance.session else {
            return nil
        }
        phase = .finishing
        utterance.ended = clock.now
        utterance.pendingCommit = status
        return (session, utterance.generation)
    }

    /// Claims the finish for `gen`: only while that utterance is current, finishing and unclaimed. A stale
    /// call (queued on the audio queue, run after the utterance ended and maybe after the next one began)
    /// does nothing: no status, no `audio.stop()` (F094 build finding).
    /// The claim, the mic stop and the commit status happen under `commitLock`, so an early final
    /// (`deliverFinal`) can't send before the commit is reported.
    func finishStarted(_ session: any SpeechSession, _ gen: Int) {
        let claimed: Bool = commitLock.withLock {
            let status: ListenStatus? = lock.withLock {
                guard phase == .finishing, let utterance = current, utterance.generation == gen,
                    !utterance.finishClaimed
                else { return nil }
                utterance.finishClaimed = true
                defer { utterance.pendingCommit = nil }
                return utterance.pendingCommit
            }
            guard let status else { return false }
            audio.stop()
            onStatus(status)
            return true
        }
        guard claimed else { return }
        Task { [weak self] in
            do throws(SpeechBackendError) {
                try await session.finish()
            } catch {
                self?.failed(gen, code: error.code)
            }
        }
    }

    func terminate(_ abort: Abort, gen: Int?) {
        _ = abortOrClose(abort, gen: gen)
    }

    /// Starting → mark the abort; listening/finishing → close. Returns false when there was no utterance
    /// (or the state was inconsistent and has been reset), so the caller may stop the mic itself.
    @discardableResult
    func abortOrClose(_ abort: Abort, gen: Int? = nil) -> Bool {
        let found: Found = lock.withLock {
            guard let utterance = current else {
                if phase != .idle && phase != .starting { phase = .idle }
                return .none
            }
            guard gen == nil || gen == utterance.generation else { return .marked }
            switch phase {
            case .idle: return .none
            case .starting:
                markAbortLocked(utterance, abort)
                return .marked
            case .listening, .finishing: return .close(utterance.generation)
            }
        }
        switch found {
        case .none: return false
        case .marked: return true
        case .close(let closeGen):
            let (status, outcome) = Self.closing(abort)
            close(closeGen, status: status, outcome: outcome)
            return true
        }
    }

    /// Ends a running utterance without a final: mic stopped, session cancelled, nothing more sent.
    func close(_ gen: Int, status: ListenStatus, outcome: ListenOutcome) {
        let closing: Utterance? = lock.withLock {
            guard phase != .idle, let utterance = current, utterance.generation == gen else { return nil }
            // Security review HIGH: while starting, begin() owns the utterance; mark it, never go idle here.
            if phase == .starting {
                markAbortLocked(utterance, Self.abort(for: status))
                return nil
            }
            current = nil
            phase = .idle
            return utterance
        }
        guard let closing else { return }
        audio.stop()
        if let session = closing.session { Task { await session.cancel() } }
        onStatus(status)
        onSpan(span(closing, outcome))
    }

    static func abort(for status: ListenStatus) -> Abort {
        switch status {
        case .stopped: .stopped
        case .audioFailed(let code): .audioFailed(code)
        case .speechFailed(let code): .speechFailed(code)
        default: .cancelled
        }
    }

    func failed(_ gen: Int, code: Int) {
        close(gen, status: .speechFailed(code: code), outcome: .speechFailed)
    }

    /// From the backend's callback thread. While starting, only mark the abort (begin() stops the mic);
    /// otherwise close on the audio queue.
    func interrupted(_ error: AudioBackendError, _ gen: Int) {
        let marked: Bool = lock.withLock {
            guard phase == .starting, let utterance = current, utterance.generation == gen else {
                return false
            }
            markAbortLocked(utterance, .audioFailed(error.code))
            return true
        }
        guard !marked else { return }
        audioQueue.async { [weak self] in
            self?.close(gen, status: .audioFailed(code: error.code), outcome: .audioFailed)
        }
    }

    func span(
        _ utterance: Utterance, _ outcome: ListenOutcome, tailUs: Int64? = nil, sttTailUs: Int64? = nil
    ) -> ListenSpan {
        lock.withLock {
            ListenSpan(
                utteranceId: utterance.id, startUs: utterance.startUs,
                firstPartialUs: utterance.firstPartialUs,
                tailUs: tailUs, audioUs: utterance.fedUs, partialsSent: utterance.partialsSent,
                partialsDropped: utterance.partialsDropped, sendFailures: utterance.sendFailures,
                resultsIgnored: utterance.assembler.ignored, outcome: outcome,
                speechEndUs: utterance.speechEndUs, sttTailUs: sttTailUs, speechUs: utterance.pause.speechUs,
                earlyFinalizations: utterance.earlyFinalizations,
                earlyFinalizeFailures: utterance.earlyFinalizeFailures, endpointed: utterance.endpointed)
        }
    }

    // MARK: - Audio

    func chunk(_ chunk: AudioChunk, _ gen: Int) {
        let next: Step = lock.withLock {
            guard phase == .listening, let utterance = current, utterance.generation == gen,
                let session = utterance.session, chunk.sampleRate > 0
            else { return .none }
            if isStopped() { return .stop }
            session.feed(chunk)
            let durationUs = Int64(chunk.frameCount) * 1_000_000 / Int64(chunk.sampleRate)
            utterance.fedUs += durationUs
            if utterance.fedUs >= Self.micros(config.maxAudio),
                let action = beginFinishingLocked(.maxDuration)
            {
                return .maxDuration(action.session)
            }
            return pauseStepLocked(utterance, session, chunk, durationUs: durationUs)
        }
        // Called on the tap thread: stopping the engine happens on the audio queue instead.
        switch next {
        case .stop: audioQueue.async { [weak self] in self?.terminate(.stopped, gen: gen) }
        case .maxDuration(let session):
            audioQueue.async { [weak self] in self?.finishStarted(session, gen) }
        case .endpoint(let session):
            audioQueue.async { [weak self] in self?.finishStarted(session, gen) }
        case .finalize(let session, let throughUs): earlyFinalize(session, throughUs: throughUs, gen)
        default: break
        }
    }

    // MARK: - Results

    func consume(_ results: AsyncThrowingStream<SpeechResult, any Error>, _ gen: Int) {
        Task { [weak self] in
            do {
                for try await result in results { self?.result(result, gen) }
                self?.resultsEnded(gen)
            } catch {
                self?.failed(gen, code: (error as? SpeechBackendError)?.code ?? ListenStatus.unknownError)
            }
        }
    }

    func result(_ result: SpeechResult, _ gen: Int) {
        defer { lock.withLock { handled += 1 } }
        let next: Step = lock.withLock {
            guard phase == .listening || phase == .finishing, let utterance = current,
                utterance.generation == gen
            else { return .none }
            if isStopped() { return .stop }
            switch utterance.assembler.apply(result) {
            case .overflow: return .overflow
            case .ignored: return .none
            case .updated: break
            }
            // While finishing, results only build the final; it follows at once, so no more partials.
            guard phase == .listening else { return .none }
            let text = TranscriptText.cap(utterance.assembler.text)
            let now = clock.now
            let tooSoon =
                utterance.lastPartialAt.map { $0.duration(to: now) < config.partialInterval } ?? false
            guard !text.isEmpty, text != utterance.lastPartialText, !tooSoon else {
                utterance.partialsDropped += 1
                return .none
            }
            utterance.lastPartialText = text
            utterance.lastPartialAt = now
            return .partial(message(utterance, text: text, isFinal: false))
        }
        switch next {
        case .stop: terminate(.stopped, gen: gen)
        case .overflow: failed(gen, code: ListenStatus.timeOverflow)
        case .partial(let message): deliver(message, gen)
        default: break
        }
    }

    func resultsEnded(_ gen: Int) {
        let next: Step = lock.withLock {
            guard let utterance = current, utterance.generation == gen else { return .none }
            switch phase {
            case .listening: return .early
            case .finishing:
                utterance.assembler.finishAll()
                let text = TranscriptText.cap(utterance.assembler.text)
                return .final(message(utterance, text: text, isFinal: true))
            case .idle, .starting: return .none
            }
        }
        switch next {
        case .early: failed(gen, code: ListenStatus.endedEarly)
        case .final(let message): deliverFinal(message, gen)
        default: break
        }
    }

    /// Under the lock.
    func message(_ utterance: Utterance, text: String, isFinal: Bool) -> HCMessage {
        HCMessage.transcript(
            tsNs: uptimeNs(),
            body: TranscriptBody(
                utteranceId: utterance.id, isFinal: isFinal, text: text,
                confidencePct: utterance.assembler.confidencePct, audioEndUs: utterance.assembler.audioEndUs))
    }

    /// A partial: sent only if its utterance is still current and listening, checked and sent under the
    /// lock, so a cancel or close can't land in between (security review LOW).
    func deliver(_ message: HCMessage, _ gen: Int) {
        if isStopped() { return terminate(.stopped, gen: gen) }
        lock.withLock {
            guard phase == .listening, let utterance = current, utterance.generation == gen else { return }
            let sent = send(message)
            if sent {
                utterance.partialsSent += 1
                if utterance.firstPartialUs == nil {
                    utterance.firstPartialUs = Self.micros(utterance.began.duration(to: clock.now))
                }
            } else {
                utterance.sendFailures += 1
            }
        }
    }

    /// The one final: claimed atomically (so a timeout or cancel can't also close it), then sent unless the
    /// latch is set.
    func deliverFinal(_ message: HCMessage, _ gen: Int) {
        let claimed: Utterance? = commitLock.withLock {
            let claim: (utterance: Utterance, commit: ListenStatus?, micOn: Bool)? = lock.withLock {
                guard phase == .finishing, let utterance = current, utterance.generation == gen else {
                    return nil
                }
                current = nil
                phase = .idle
                // The recognizer ended before the finish ran: stop the mic and report the commit here.
                let micOn = !utterance.finishClaimed
                utterance.finishClaimed = true
                defer { utterance.pendingCommit = nil }
                return (utterance, utterance.pendingCommit, micOn)
            }
            guard let claim else { return nil }
            if claim.micOn { audio.stop() }
            if let commit = claim.commit, !isStopped() { onStatus(commit) }
            return claim.utterance
        }
        guard let claimed else { return }
        if isStopped() {
            audio.stop()
            if let session = claimed.session { Task { await session.cancel() } }
            onStatus(.stopped)
            onSpan(span(claimed, .stopped))
            return
        }
        let sent = send(message)
        let (tailUs, sttTailUs): (Int64?, Int64?) = lock.withLock {
            if !sent { claimed.sendFailures += 1 }
            let now = clock.now
            return (
                claimed.ended.map { Self.micros($0.duration(to: now)) },
                sttTailLocked(claimed, now: now)
            )
        }
        onStatus(.finished)
        onSpan(span(claimed, .finalSent, tailUs: tailUs, sttTailUs: sttTailUs))
    }
}
