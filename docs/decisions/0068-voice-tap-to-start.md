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

## Amendment (2026-12-22, 20:21): keeps listening until the user turns it off

**Status:** accepted (human 2026-12-22: "the voice input cuts off after a few seconds, it should keep listening to
me until i turn it off"). Merged without deep review. Supersedes "It ends by itself" and "Nothing heard" above, and
ADR 0069's 600 ms endpoint for the voice key (`EndpointConfig.tapToStart` stays, unused by the app).

- **Press ⌃⌥V once:** listening starts (Tile listening, live caption). **It keeps listening** through pauses and
  silence: the client runs `ListenConfig.voiceKey` (`EndpointConfig.voiceKey`: no endpoint); the app's 2.5 s
  no-new-words end and 5 s no-speech cancel are removed.
- **Press again:** `listen{end}`: the mic stops and the recognizer finalizes at once; the whole transcript is
  submitted as one task (the bar's one submit path, F185 semantics). The early finalize at 300 ms of quiet is kept
  so each pause has already settled the text and the second press only finalizes the words after the last pause.
  A send that caught no words says "Didn't hear anything." (no words while the mic was open) or "Didn't catch
  that."
- **Esc cancels**, nothing sent; unchanged (the stop tap only listens: Esc is never swallowed, double-Esc Stop as
  before).
- **The cap is 2 minutes** (`maxAudio` 120 s, backstop 122 s, finalize timeout 3 s since a timeout drops the
  utterance). At the cap, what was heard is submitted (`max_duration`, as before). The caption counts down over
  the last 10 s ("Sending in 9 s — press ⌃⌥V to send now"). App watchdog: listening 128 s, finishing 6 s; the app's
  numbers (`PTTWatchdog.capSeconds`, windows) are pinned to the client's live config in PushToTalkReservedTests.
  Docs checked 2026-12-22: Apple's "Plan for a one-minute limit on audio duration" is on
  [SFSpeechRecognizer](https://developer.apple.com/documentation/speech/sfspeechrecognizer) (a network service);
  [SpeechAnalyzer](https://developer.apple.com/documentation/speech/speechanalyzer),
  [SpeechTranscriber](https://developer.apple.com/documentation/speech/speechtranscriber) and
  [DictationTranscriber](https://developer.apple.com/documentation/speech/dictationtranscriber) state no duration
  limit (SpeechAnalyzer documents only a cap on simultaneous analyzers). 2 minutes is our own choice: the task
  text limit is 2000 scalars, about two minutes of fast speech. A final over that limit opens the task bar with
  the text and "too long", to trim and send by hand (nothing is sent).
- **Caption:** the running transcript's newest 140 characters (sanitised whole first, then the head trimmed with
  "…", up to four lines), and a fixed second line "Listening — press ⌃⌥V to send, Esc to cancel" (the key is the
  configured preset). Before any words, that line is the caption itself. Menu: "Press ⌃⌥V to talk, again to send";
  the "Voice key" submenu still sets the key.
- **Unchanged:** a transcript is user intent and never authorises anything (the brain's gate decides every action);
  controls and bidi characters are stripped before display and before submit; callbacks stay non-blocking and no
  status is reported under the controller lock.

**Consequences:** an utterance left open by mistake listens for up to 2 minutes and then submits what it heard (the
countdown says so; Esc cancels). The live caption grows with the transcript; a live look at its layout on the
human's Mac is still needed.
