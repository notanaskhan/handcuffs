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

## Amendment (2026-12-23): hands-free listening — one press, many commands

**Status:** accepted (human 2026-12-23: "why do i have to press the push to talk button again to send, i just want
it to be able to do it just by voice, no clicking again to send a command"). Merged without deep review.
Supersedes "Press again: send" in the 2026-12-22 amendment; the 2-minute cap, caption sanitising and Esc stay.

- **Press ⌃⌥V once:** listening mode ON (`PTTModel.handsFree`; Tile listening, caption). It stays on until turned
  off. A press within 0.4 s of the mode's start is the same press (auto-repeat).
- **Each command auto-sends on a smart pause.** The client's endpoint (`EndpointConfig.handsFree`, the live
  `ListenConfig.voiceKey`): 1.2 s of quiet after speech with words commits the utterance
  (`handsFreeEndpoint`); while the words so far sound unfinished (`UnfinishedSpeech`: last word "and", "then",
  "to", "the", "a", "so", "but", "or", "with", "for"…, or a trailing comma, semicolon, colon, dash or ellipsis) it
  waits 2.2 s (`handsFreeUnfinishedEndpoint`). This is F094's `PauseDetector` with one optional field
  (`unfinishedEndpointAfter`) and a transcript-tail check read only once the short endpoint is reached; no new
  audio code. The early finalize at 300 ms stays, so the final is usually ready at the commit.
- **Then the next utterance.** On the utterance's terminal report (`finished`, an Esc `cancelled`, `timed_out`)
  the app sends a fresh `listen{start}` (new id). In the client that is a new `ListenController` utterance with a
  new recognizer session; the mic stops between utterances (a few hundred ms in which words are not heard — the
  caption shows the opening state). The cached probe is reused. `VoiceWiring` no longer keeps finished begin
  tasks (they used to accumulate one per press; harmless then, a leak in hands-free). The 2-minute cap applies
  per utterance; a silent room restarts the utterance every 2 minutes with nothing sent.
- **What a final is** (`HandsFreeCommand.classify`, on the cleaned text — controls and bidi dropped as
  `TaskInput.clean` — case- and punctuation-insensitive, whole utterance only, filler words "um", "uh", "hmm"…
  never counted):
  - fewer than 2 real words → ignored, nothing sent ("Didn't catch that." in the caption when there was one word;
    silent when there were none);
  - "stop" / "cancel" alone → the menu's Stop (`TaskBarModel.Effect.stop`, the same route the menu item and the
    task bar's Stop use; never a new authority) — only while a task is pending; otherwise the caption says
    "Nothing to stop." and listening goes on. The Stop ends the tree, its client and the mic with it, so
    listening mode ends; nothing reopens the mic by itself after a Stop (press ⌃⌥V again). "stop the music" is a
    task;
  - "stop listening" alone → listening off, nothing sent;
  - anything else → a task through the bar's one submit path (`submitVoice`), exactly like typing. **F185
    replacement semantics are kept**: a command while a task runs replaces it (the brain stops the old task
    first). Queueing was not built: replacement is the existing tested path and a queue would add a second place
    that holds user intent. The submit rule is checked at each submit (a card up, starting, stopping: refused, the
    caption says why, nothing sent). The target is re-captured when each command ends (the frontmost app; kept
    when that is handcuffs itself or not allowed) — a hint, never authority.
- **Turning it off:** a second press (an utterance in progress is ended and what was heard is still classified
  and sent; the caption then says "Stopped listening."), "stop listening", a Stop, the tree's end, a refusal or
  failure from the client, closing the task bar, the watchdog, or 3 utterances in a row that end within 1 s with
  no words (a loop guard: "Voice input didn't start. Try again.").
- **Esc** cancels only the utterance in progress (the client's stop tap, as before); nothing is sent and listening
  goes on with a new utterance. Double-Esc Stop is unchanged (it ends the tree, and listening with it).
- **Typed tasks while listening** are refused ("Already listening.") as before: the brain refuses a `task` while
  an utterance is open and not finishing (F102 L2). Press ⌃⌥V to stop listening, then type.
- **Copy:** menu "Press ⌃⌥V to start listening; just talk — Atlas acts when you pause. Press again to stop
  listening." (the agent's display name); caption "Listening — just talk; ⌃⌥V to stop listening, Esc to cancel";
  the cap countdown "Sending in 9 s — pause to send now". Fixed lines (`voiceHint`) now also show while listening
  when no words are in the caption.

**Authority model change and risks.** Voice now submits without any key press per command. A transcript is still
user intent only: every action goes through the brain's gate (sends, spends, grants, password managers still ask,
on a card that voice cannot answer — F153: nothing is submitted while a card is up). Spoken "stop" can only reach
Stop, which can only stop. **Speaker audio:** while listening, sound from the Mac's speakers or the room (a video,
a call, another person) can be transcribed and submitted as a command. Mitigations: the mode is visible (Tile
listening, the caption shows what was heard), single words and filler are ignored, the gate still decides every
action, and the user turns the mode off when not talking to the agent. Not mitigated: a 2+ word phrase from the
speakers becomes a task. **Optional wake word** ("Atlas, …") is the later fix: the seam is
`HandsFreeCommand.classify` (an utterance without the wake word would be `.ignore`); not built now.

**Consequences:** the mic stays open (in per-utterance sessions) for as long as the mode is on; the brain warms
the route at each utterance start (a connection warm, no model request). Thresholds (1.2 s / 2.2 s, the word lists)
need a live check on the human's Mac and voice.

## Amendment 2026-12-23 (b): human decisions on hands-free safety
- **Name while a task runs (decision (c)):** while a task is running, a spoken task must start with the agent's
  name ("Atlas, …", "hey Atlas …", "ok Atlas …"); without it nothing is sent and the caption says "Atlas is busy.
  Say "Atlas, …" to give a new task." "stop" / "cancel" and "stop listening" never need the name. With nothing
  running, the name is optional and dropped from the task text (`HandsFreeCommand.classify(_:taskRunning:name:)`).
- **Idle auto-off:** hands-free turns itself off after 3 minutes with no command (`PTTModel.idleLimitSeconds`),
  checked when an utterance ends; the caption says "Stopped listening after 3 minutes without a command."

## Amendment 2026-12-23 (c): ending on settled words
Live, the client's silence-based pause end never fired (fillers, room sound), so the human still had to press the key
a second time. The app now also ends an utterance once its words stop changing for 1.5 s (2.5 s when the words end
mid-thought: a continuation word, comma, dash or ellipsis), by sending the same `.end` the second press sends
(`PTTSettle.swift`). The final transcript then follows the same classify → submit → gate path; nothing new is
authorised. Room sound can't fake it: only new recognised words restart the timer.

## Amendment 2026-12-24: listening is a switch, no wake word, Atlas's own UI never gets in the way
Human direction (docs/general-agent.md § 3, § 6, § 7 last bullet, § 9), Phase A. Supersedes amendment 2026-12-23 (b)
and the 3 s task-stream gap.
- **No wake word, ever.** `HandsFreeCommand.needsName` and `.continueTask` are gone. With no task running a spoken
  request is a task; while one runs everything said is a follow-up of it (`.followUp` → `task{follows}`, the brain's
  "The user added: …"; corrections, additions, "instead …", "no, …" all go in that way and the model decides).
  Nothing spoken replaces a running task; "stop" stops it, "stop listening" turns the mic off. A leading name is
  optional and dropped. After a task ends, the next request always names it in `follows`; the brain's existing
  60 s carry window (`CARRY_WINDOW_NS`) decides whether it carries. `PTTModel.continueGap` is removed.
- **Seam for "is this meant for Atlas":** `PTTModel.addressedToAtlas(text, taskRunning)`; Phase A says yes to all
  speech. The classifier (§ 6) plugs in there.
- **No time limit.** `PTTModel.idleLimitSeconds` is removed. Listening goes off on a second press, "stop listening",
  a Stop, the tree's end, a failure, or the Mac locking / sleeping (`SuspendWatch`: NSWorkspace willSleep,
  screensDidSleep, sessionDidResignActive, plus the undocumented `com.apple.screenIsLocked`, best effort), which
  cancels the utterance in progress (nothing half-heard is sent) and is never undone by a wake.
- **Mic indicator in every state:** the indicator stays on between utterances while the mode is on (the Tile shows
  listening and the caption stays up for the whole time the mic is on). Unchanged: the Tile's mic priority.
- **Barge-in, Phase A:** a key press while Atlas speaks only stops the speech (listening stays on) and drops the
  transcript guard at once (no echo grace: the user cut it off); the 1 s echo grace stays for speech that ended on
  its own. Spoken barge-in needs the input to tell the user's voice from Atlas's (AEC work, later).
- **No separate window after speech:** a dictation over the task cap no longer opens the task bar; the caption says
  so (the field keeps the text). The step trail is compact: one line per step, the newest 3 (`StepBoard.trailRows`),
  the task line one line.
- **Atlas's own windows are not the user taking over.** The client's `OwnApps` now includes the menu-bar app's pids
  (`dev.handcuffs.app`). `ScreenOwner` ignores input that went to one of our windows (`OwnInputFilter`: the topmost
  window under the pointer is ours, skipping the client's click-through cursor overlay; or a key while one of ours
  has the AX keyboard focus), from a ≤ 100 ms snapshot refreshed off the tap thread. The brain also lets the approved
  step after a card answer wait for 0.35 s of quiet (at most 0.8 s, inside the 2 s ticket) instead of refusing it
  `user_active` (`yield_wait.after_approval`).
- **Atlas's overlays never block a click.** The step column ignores the mouse except while the user's own pointer
  rests on it (`PanelHover`/`StepHover`, a 20 Hz poll with no event monitor: a pointer change with no HID mouse
  move in the last 0.1 s is a warp, the agent's, so an agent pointer on it leaves it click-through and hidden for
  the click). App guardrail G-A1 allows exactly the read `CGEventSource.secondsSinceLastEventType(.hidSystemState`
  in `HCAppUI/StepHover.swift` (read-only; nothing else of CGEvent in the app). Its window level is `PanelHover.layer`
  (4). `appAt` (hit-test and stale-click guard) skips all our windows, as screenshots do; before a pointer action
  `OwnWindows.cover` refuses `busy` (the loop pauses) when a window of ours that takes clicks (card, task bar,
  settings) is over the point, and waits 80 ms after the warp when the step column is (its 20 Hz check).
- **Needs a live check:** that the AX focused application is the menu-bar app while its non-activating task bar
  is key; that the HID move age tells the user's moves from the client's warps; the step column's hover switch (Stop still clickable);
  lock / sleep notifications; stale refusals gone in a maximised browser window.

### Security pass 2026-12-24 (phase-a-listen)
- **HIGH 1 fixed:** `OwnInputFilter` judges only with a snapshot at most `maxAgeNs` (100 ms) old, dated from when its
  reads began; older, missing or unknown reads (no list, no pointer, AX focus failed) are the user's input, so the
  agent yields. The refresh starts at 50 ms. This also covers the AX focus lag right after our panel loses the
  keyboard (MEDIUM c); the client can't see the app's `didResignKey`, so no extra refresh hook.
- **HIGH 2 fixed:** after the warp and settle, a pointer action is refused `busy` unless no window of ours is still
  visible at the point (the column hides itself, alpha 0, when click-through under a pointer it didn't get from the
  user); re-checked before every button down (each click of a double click) and for scroll and the drag's start
  (a drag's events go to the window it starts on; its end is checked for click-taking windows of ours). Defence in
  depth: the step column, task bar, card and Live panels drop every mouse event carrying the client's marker
  (`AgentClickFilter`, `PanelHover.dropsAgentClick`; unreadable: dropped). The card and the Live switch already
  took only HID-made clicks.
- **MEDIUM (a) fixed:** the menu-bar app's pid is an ancestor of the client (sysctl ancestry, ≤ 4 levels) running as
  `dev.handcuffs.app`, never any process claiming that bundle id.
- **MEDIUM (b) fixed:** a click or move on the step column counts as the user's (it may reach the app behind it).
- **MEDIUM (d) fixed:** the screen saver's start (`com.apple.screensaver.didstart`, best effort) turns listening off.
- **MEDIUM (e):** the first press while Atlas speaks only stops the speech; the caption says "Stopped talking —
  still listening." A second press turns listening off.

## Amendment 2026-12-25: no task end turns listening off

Human (live): "if the agent fails at a task and stops, it doesn't listen to me beyond that." Hands-free listening
now ends only on a second press, "stop listening", a Stop (spoken, menu, panel, double Esc, watchdog: the tree
ends, as above), the Mac locking/sleeping/screen saver, or the mic / Private mode refusing. Never on a task's end:
the next utterance no longer depends on a usable target (it is recaptured, else the last utterance's app is used;
the submit still checks it), closing the bar cancels only the open utterance, a tree that ends without a Stop
resumes on the next ready tree (`PTTModel.hostChanged`), speech/audio failures and a busy relay are retried
(bounded by `maxQuickEnds`; app-cancelled utterances don't count), and Atlas's speech has a guard
(`speechGuardSeconds`) so a lost end callback can't drop transcripts forever. PTTResume.swift.
