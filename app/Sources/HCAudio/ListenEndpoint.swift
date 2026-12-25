import Foundation

/// F094: the trailing pause (contract Decisions 2–4, Rev 2). No new phase: an endpoint takes F093's own
/// listening → finishing step, and the early finalize sends and closes nothing.
extension ListenController {
    /// Under the lock, for a chunk just fed while listening: what the pause detector asks for.
    func pauseStepLocked(
        _ utterance: Utterance, _ session: any SpeechSession, _ chunk: AudioChunk, durationUs: Int64
    ) -> Step {
        let seen = utterance.pause.observe(
            level: chunk.level, durationUs: durationUs, hasText: utterance.assembler.hasText,
            unfinished: { UnfinishedSpeech.isUnfinished(utterance.assembler.text) })
        if utterance.cloud != nil, let payload = chunk.payload as? any PCM16Convertible {
            utterance.cloud?.push(
                payload.pcm16Mono(sampleRate: CloudAudioTap.sampleRate), speech: seen.isSpeech)
        }
        if seen.isSpeech {
            utterance.speechEndUs = utterance.fedUs
            utterance.speechEndAt = clock.now
        }
        switch seen.decision {
        case .none: return .none
        case .finalize:
            utterance.earlyFinalizations += 1
            return .finalize(session, utterance.fedUs)
        case .endpoint:
            guard let action = beginFinishingLocked(.endpointed) else { return .none }
            utterance.endpointed = true
            return .endpoint(action.session)
        }
    }

    /// Fire and forget: nothing awaits it, and it gates nothing. Its results come through the results
    /// stream (with every F093 check); a throw is only counted, and only on the utterance still current.
    func earlyFinalize(_ session: any SpeechSession, throughUs: Int64, _ gen: Int) {
        Task { [weak self] in
            do throws(SpeechBackendError) {
                try await session.finalize(throughUs: throughUs)
            } catch {
                self?.earlyFinalizeFailed(gen)
            }
        }
    }

    func earlyFinalizeFailed(_ gen: Int) {
        lock.withLock {
            guard let utterance = current, utterance.generation == gen else { return }
            utterance.earlyFinalizeFailures += 1
        }
    }

    /// Under the lock: the last speech chunk's arrival → `now`, if that chunk's level was known.
    func sttTailLocked(_ utterance: Utterance, now: C.Instant) -> Int64? {
        guard utterance.pause.lastSpeechLevelKnown, let end = utterance.speechEndAt else { return nil }
        return Self.micros(end.duration(to: now))
    }
}
