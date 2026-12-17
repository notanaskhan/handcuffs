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
        let status: ListenStatus = abort == .stopped ? .stopped : .cancelled
        onStatus(status)
        onSpan(span(utterance, abort == .stopped ? .stopped : .cancelled))
        return status
    }

    // MARK: - Finishing and closing

    /// Under the lock: listening → finishing. Returns the session to finish.
    func beginFinishingLocked() -> (session: any SpeechSession, gen: Int)? {
        guard phase == .listening, let utterance = current, let session = utterance.session else {
            return nil
        }
        phase = .finishing
        utterance.ended = clock.now
        return (session, utterance.generation)
    }

    func finishStarted(_ session: any SpeechSession, _ gen: Int, status: ListenStatus) {
        audio.stop()
        onStatus(status)
        Task { [weak self] in
            do throws(SpeechBackendError) {
                try await session.finish()
            } catch {
                self?.failed(gen, code: error.code)
            }
        }
    }

    func terminate(_ abort: Abort, gen: Int?) {
        let closeGen: Int? = lock.withLock {
            guard let utterance = current, gen == nil || gen == utterance.generation else { return nil }
            switch phase {
            case .idle: return nil
            case .starting:
                utterance.abort = utterance.abort == .stopped ? .stopped : abort
                return nil
            case .listening, .finishing: return utterance.generation
            }
        }
        guard let closeGen else { return }
        if abort == .stopped {
            close(closeGen, status: .stopped, outcome: .stopped)
        } else {
            close(closeGen, status: .cancelled, outcome: .cancelled)
        }
    }

    /// Ends a running utterance without a final: mic stopped, session cancelled, nothing more sent.
    func close(_ gen: Int, status: ListenStatus, outcome: ListenOutcome) {
        let closing: Utterance? = lock.withLock {
            guard phase != .idle, let utterance = current, utterance.generation == gen else { return nil }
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

    func failed(_ gen: Int, code: Int) {
        close(gen, status: .speechFailed(code: code), outcome: .speechFailed)
    }

    func interrupted(_ error: AudioBackendError, _ gen: Int) {
        close(gen, status: .audioFailed(code: error.code), outcome: .audioFailed)
    }

    func span(_ utterance: Utterance, _ outcome: ListenOutcome, tailUs: Int64? = nil) -> ListenSpan {
        lock.withLock {
            ListenSpan(
                utteranceId: utterance.id, startUs: utterance.startUs,
                firstPartialUs: utterance.firstPartialUs,
                tailUs: tailUs, audioUs: utterance.fedUs, partialsSent: utterance.partialsSent,
                partialsDropped: utterance.partialsDropped, sendFailures: utterance.sendFailures,
                resultsIgnored: utterance.assembler.ignored, outcome: outcome)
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
            utterance.fedUs += Int64(chunk.frameCount) * 1_000_000 / Int64(chunk.sampleRate)
            guard utterance.fedUs >= Self.micros(config.maxAudio), let action = beginFinishingLocked() else {
                return .none
            }
            return .maxDuration(action.session)
        }
        switch next {
        case .stop: terminate(.stopped, gen: gen)
        case .maxDuration(let session): finishStarted(session, gen, status: .maxDuration)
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

    func deliver(_ message: HCMessage, _ gen: Int) {
        if isStopped() { return terminate(.stopped, gen: gen) }
        let sent = send(message)
        lock.withLock {
            guard let utterance = current, utterance.generation == gen else { return }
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
        let claimed: Utterance? = lock.withLock {
            guard phase == .finishing, let utterance = current, utterance.generation == gen else {
                return nil
            }
            current = nil
            phase = .idle
            return utterance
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
        let tailUs: Int64? = lock.withLock {
            if !sent { claimed.sendFailures += 1 }
            return claimed.ended.map { Self.micros($0.duration(to: clock.now)) }
        }
        onStatus(.finished)
        onSpan(span(claimed, .finalSent, tailUs: tailUs))
    }
}
