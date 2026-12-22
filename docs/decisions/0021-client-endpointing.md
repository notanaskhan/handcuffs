# 0021 — Endpointing for on-device speech: energy VAD in the client, early finalize, `stt_tail` in ListenSpan

**Status:** proposed (F094, 2026-12-17). Contract: docs/sprints/F094.md. **Amended 2026-12-22 (tap to start, ADR 0068):** merged via branch tap-to-talk; the app uses an 800 ms endpoint (`EndpointConfig.tapToStart`, finalize still at 300 ms), and the commit status is reported with no lock held (security MEDIUM fixed: a final that arrives meanwhile waits on the utterance).

**Context.** F093 ends an utterance only on push-to-talk release (or the 30 s cap), and asks SpeechAnalyzer to
finalize only then, so end of speech → final transcript includes however long the user keeps holding. Spec
B-16 wants transcription to start in the trailing pause; § 7 measures from end of speech. Plan § 2.2 puts
"endpointing policy" in the brain's `audio` module, but with on-device STT (Q8, ADR 0016) the audio never
reaches the brain.

**Decision.**
- **Where:** endpointing for the on-device path lives in HCAudio (client). Brain-side STT (F095) keeps its own.
- **Detector:** energy VAD on per-chunk RMS levels (`AudioChunk.level`, whole dBFS, computed in the real tap;
  `nil` = unknown = speech). Pure `PauseDetector` decides in audio time: margin 10 dB over a noise floor that
  starts at −60, drops at once and rises ≤ 1 dB per second of audio on silence chunks only, clamped −90…−40;
  chunks at or below −100 dBFS (digital silence) count as silence but never move the floor; invalid config
  values clamp to these defaults and an endpoint not above the finalize point becomes release-only; 100 ms of speech
  before silence counts; 300 ms of trailing silence → `SpeechAnalyzer.finalize(through:)`; 500 ms → the
  utterance commits like a release (only if the assembled text is non-empty). `endpointAfter = nil` is
  release-only.
- **Not used:** `SpeechDetector` (its `results` "may throw an error, but will otherwise remain empty"; it only
  gates transcription and may drop speech; banned by guardrail); result-gap timing (no documented relation to
  pauses, depends on recognizer scheduling); `DictationTranscriber` `.frequentFinalization` (less accurate
  everywhere, dictation only); `volatileRange` / `volatileRangeChangedHandler` (they say what the
  recognizer may still revise, including "pending analyses", not whether the user is speaking).
- **Safety:** no new phase; the endpoint reuses F093's finishing transition, so one final per utterance and
  the stop latch rules are unchanged. Early finalize sends nothing and its errors are counted, never fatal.
- **Timing:** `ListenSpan.sttTailUs` = arrival of the last speech chunk → final sent (injected clock), plus
  `speechEndUs` (audio time). Known bias: understates by up to one chunk (~85 ms) plus input latency. No wire
  change; `sttTailUs` is nil when the last speech chunk's level was unknown. Forwarding it to the brain's timing JSONL is F102/planner work.

**Spec § 7.** The 400 ms p50 end of speech → dispatch target rests on the release path (early finalize
keeps the tail short when the user lets go soon after speaking). The 500 ms endpoint is a fallback for a user
who keeps holding and on its own cannot meet 400 ms; benchmarks report `stt_tail` split by `endpointed`.

**Consequences.** A thinking pause ≥ 500 ms while holding can cut a command short (the final still goes
through the gate as user intent); the threshold is config and the human may choose release-only. Levels need
calibration on real mics (manual check). One more Speech call (`finalize(through:)`).

**Docs** (fetched 2026-12-17; SDK: CLT 27.3, `Speech.swiftmodule/arm64e-apple-macos.swiftinterface`):
- https://developer.apple.com/documentation/speech/speechanalyzer/finalize(through:)
- https://developer.apple.com/documentation/speech/speechanalyzer/volatilerange
- https://developer.apple.com/documentation/speech/speechdetector ·
  https://developer.apple.com/documentation/speech/speechdetector/results ·
  https://developer.apple.com/documentation/speech/speechdetector/init(detectionoptions:reportresults:)
- https://developer.apple.com/documentation/speech/speechtranscriber
- https://developer.apple.com/documentation/speech/dictationtranscriber/reportingoption/frequentfinalization
