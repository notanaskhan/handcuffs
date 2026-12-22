# 0068 — Voice key: tap to start, ends by itself

**Status:** accepted (human decision 2026-12-22: "yes switch to tap to start"). Merged without deep review.
Amends ADR 0043 (push-to-talk) and ADR 0021 (endpointing, merged with it).

## Context

Live on the human's Mac every hold of ⌃⌥V ended 35–190 ms after the mic opened: the ⌃ and ⌥ key-ups arrived
300–400 ms after the press (a tap, or macOS ending the chord as the modifiers lift), and Carbon reported the
release. The human wants voice that feels like talking to someone, not holding three keys.

## Decision

- **Press once.** A key-down of the voice key (⌃⌥V by default, still configurable) starts listening at once.
  Releases are ignored: `HotkeyDispatch` routes no release for either role, and the wiring passes no release
  handler. A press within 0.4 s of the start is the same press (auto-repeat).
- **It ends by itself.** In the client, F094's energy endpoint (`EndpointConfig.tapToStart`: 800 ms of trailing
  quiet after at least 100 ms of speech and some words; early finalize from 300 ms) commits like a release; on the
  wire it is `finishing`. In the app, 2.5 s with no new words also sends `listen{end}` (a backstop for rooms too
  loud for the level detector). A second press ends it; the 30 s cap still ends it.
- **Nothing heard.** No words within 5 s of `listening`: the app cancels, and the caption shows
  "Didn't hear anything." for 3 s.
- **Esc cancels.** The client's listen-only stop tap already sees every key; it now also forwards each user Esc
  (not auto-repeat, not a key the client posted) to the voice wiring, which cancels the open utterance on its own
  queue. Nothing is submitted. Esc is never consumed, so double-Esc Stop works as before. The menu-bar app keeps
  its "no event monitors" guardrail (G-T4).
- **UI.** The task bar stays closed while listening; the Graphite caption is the UI (sanitised transcript tail,
  then the end hint). A refusal at the press (busy, microphone, no target, speech not ready) opens the bar with its
  fixed line, as before. The menu says "Press ⌃⌥V and speak"; the submenu is "Voice key".
- **Unchanged.** The final transcript goes through the task bar's one submit path (F185 replacement semantics); a
  transcript is user intent and never authorises anything (the brain's gate decides every action). Typed tasks
  (⌃⌥Space) are unchanged.
- **F094 MEDIUM.** The commit status is now reported with no controller lock held (`commitLock` removed). When the
  recognizer's final arrives while the finish is still reporting, the final waits on the utterance and the finish
  sends it right after the commit, so commit-before-final still holds and a slow `onStatus` stalls nothing.

## Consequences

A thinking pause of 800 ms can end a request early (the final still goes through the gate). Esc cancels only when
the stop tap runs (Input Monitoring granted); otherwise a second press ends listening. Level thresholds need a live
check on the human's mic.
