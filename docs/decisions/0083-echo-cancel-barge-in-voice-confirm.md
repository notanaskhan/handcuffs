# 0083 — Echo cancellation, spoken barge-in, voice yes/no

**Status:** accepted (human 2026-12-24: "if I interrupt with my voice while it's speaking it keeps speaking; it
should instantly pause and listen, it should feel conversational"; docs/general-agent.md § 6 "always listening",
"filter out other sound", § 7 "ask by voice"). Amends ADR 0068 (amendment 2026-12-24, "Barge-in, Phase A") and
ADR 0080 § 1 (spoken answers). Branch `voice-barge-in`; not run live.

## Context

The client's mic had no echo cancellation, so the app dropped every transcript while Atlas spoke (PTTSpeak's
`speaking` guard) and for 1 s after (`echoGrace`); only a key press could cut Atlas off. Media playing on the Mac
could also become commands (ADR 0068 2026-12-23 "Speaker audio: not mitigated").

## Decision

1. **Echo cancellation in the client's mic** (HCAudio/RealAudioBackend). Each capture first enables Apple's voice
   processing on the input node (`setVoiceProcessingEnabled(true)`, engine stopped, before the format is read).
   Apple: "the input node does signal processing on the incoming audio (taking out any of the audio that is
   played from the device at a given time from the incoming audio)" — the device's output, so Atlas's voice (the
   menu-bar app's AVSpeechSynthesizer) and any media are taken out, not only this process's audio. Enabling it on
   the input also enables it on the output node. Other-audio ducking is set to its minimum with advanced ducking
   off (`voiceProcessingOtherAudioDuckingConfiguration = .init(enableAdvancedDucking: false, duckingLevel: .min)`)
   so music and videos keep their volume. With voice processing the processed signal is channel 0; a
   multi-channel float input is reduced to channel 0 before conversion (a mixdown would blend raw channels).
   - **Fallback to the raw mic** when enabling it or starting the engine throws, or when it delivers
     `EchoWatch.silenceSeconds` (2 s) of exact digital zeros (seen with some Bluetooth / multi-channel devices).
     The raw mic starts on a fresh engine with the same tap, so frame numbers run on and the utterance continues.
     The device then keeps the raw mic until the devices change (`EchoPlan`), so each hands-free utterance doesn't
     lose 2 s again. Any non-zero sample settles the watch (a muted mic later is not a fallback).
   - A configuration change within 1 s of a voice-processing start is treated as part of its start-up (not an
     interruption); later ones end the utterance as before and reset the plan.
   - **The mode is reported:** `AudioBackend.echoMode` / `observeEcho`; the client sends it on `listening`
     (`listen_status.echo`, protocol v1.20: `cancelled | raw | null`) and again as a second `listening` when it
     falls back mid-utterance; the brain passes it to the app as `mic.echo` (app channel 1.14). A backend or
     brain that doesn't say counts as `raw`.
2. **Spoken barge-in** (HCAppCore/PTTBargeIn, ReplyEcho). Only while the active mic said `cancelled`:
   - When Atlas starts speaking, the open utterance is cancelled so a fresh one hears only from the start of the
     speech. Each transcript's words beyond those already judged Atlas's own are compared with the words being
     spoken (normalised: case, punctuation and diacritics folded): up to 3 words are echo only as an in-order run
     of the reply; longer stretches when ≥ 60 % of their words are in it. Two or more words not in the reply, or
     "stop" / "cancel" (always, even if Atlas says them) or "wait" / "pause" alone, are the user.
   - **The first such partial stops the speech** (`AVSpeechSynthesizer.stopSpeaking(at: .immediate)`, synchronous
     on the main queue: target < 200 ms from that partial; the client sends partials every 100 ms). Listening goes
     on; the utterance is the next input under the existing rules (a follow-up while a task runs, else a new
     request carrying the last one, an answer to an ask). Atlas's words are never shown and are cut out of the
     caption and the final. If the user only said "stop" / "cancel", only the speech stops ("Stopped talking —
     still listening."), never the menu's Stop.
   - When the speech ends on its own: no cancel and no grace; Atlas's words are still recognised for 0.5 s
     (`echoTail`, the room and output latency).
   - **Raw mic** (fallback, or a mic that doesn't say): unchanged — every transcript dropped while speaking, the
     utterance cancelled at the end, a 1 s grace; a key press still barges in. A fallback mid-speech restores the
     guard at once.
3. **Voice yes/no for cards** (HCAppCore/VoiceConfirm, PTTCard; HCMenuBar wiring). The brain's card path
   (`confirm_show`) is unchanged and `send_hold.ask_by_voice` stays None: the app asks by voice on the card it
   already shows. Only a must-approve card whose every reason is the gate's send row (`always_confirm.send`,
   `name_floor.send`, `name_floor.submit`) or delete row (`always_confirm.delete`, `name_floor.delete`: a delete
   control, a files trash of more than 10 items), with no hidden reasons (`more_why == 0`). Money
   (`always_confirm.spend`, `name_floor.pay`), grants, quitting, overwrites, newline sends and heads-up cards are
   never answered by voice; payment stays the human's (§ 7).
   - While listening is on, the app speaks "Send this in Messages? Say yes or no." (or "Delete this …"; the app
     name is the card's escaped field, capped). The next final is the card's answer before anything else: a
     closed set of whole-utterance yes words ("yes", "yeah", "ok", "go ahead", "send it", the plain yes of
     es/fr/de/pt/it/ru/ja/zh/ar/hi) answers yes; "no", "cancel", "stop", "don't"… answers no; anything else
     re-asks once ("Sorry, I didn't catch that. …"), and a second miss answers no. Silence or filler does nothing
     (the card's own 30 s limit runs). "stop listening" keeps its meaning.
   - A spoken yes needs the card armed and visible, like a click (the brain's 0.5 s dwell, r4); a no only an
     unanswered card. The reply is built by `ConfirmCardModel.spoken` (G-C1: replies only in the card model;
     `model.spoken(` only in ConfirmDriver, `driver.spoken(` only in ConfirmWiring; no voice file names the
     pop-up — the voice model gets closures from the app delegate). The card stays visible for a click; when it is
     answered or closed, a question still being spoken stops.
   - Echo: the question's own "yes or no" is a run of the reply, so it is echo with cancellation, and dropped by
     the raw guard without it; the user's answer counts once the question ends (or by cutting in with words that
     aren't the question's).

## Docs checked (2026-12-24)

- [AVAudioIONode.setVoiceProcessingEnabled(_:)](https://developer.apple.com/documentation/avfaudio/avaudioionode/setvoiceprocessingenabled(_:))
  (macOS 10.15+; the header's discussion quoted above, SDK macOS 27.3).
- [AVAudioInputNode.voiceProcessingOtherAudioDuckingConfiguration](https://developer.apple.com/documentation/avfaudio/avaudioinputnode/voiceprocessingotheraudioduckingconfiguration)
  and [AVAudioVoiceProcessingOtherAudioDuckingConfiguration](https://developer.apple.com/documentation/avfaudio/avaudiovoiceprocessingotheraudioduckingconfiguration)
  (macOS 14.0+; levels default / min / mid / max; default: advanced off, level default).
- [AVAudioEngine](https://developer.apple.com/documentation/avfaudio/avaudioengine) and its configuration-change
  notification; [AVSpeechSynthesizer.stopSpeaking(at:)](https://developer.apple.com/documentation/avfaudio/avspeechsynthesizer/stopspeaking(at:))
  ("stopping the synthesizer immediately cancels speech and removes all unspoken utterances").

## Credit

The idea of judging what the mic hears while a reply plays against the reply's words, and of giving up on voice
processing after ~2 s of digital silence, comes from Skyfall (MIT), read as a reference only (ReplyEcho.swift,
MicSource.swift). No code was copied; the thresholds, state and wiring here are our own.

## Consequences and risks

- With echo cancellation on, the speaking guard no longer protects a command from the speakers: a phrase that
  leaks past cancellation and isn't Atlas's own words (another app's audio is cancelled too, but a person in the
  room or a call participant isn't) becomes input, as any speech does when Atlas is silent. Every action still
  goes through the brain's gate; payment is never by voice.
- A spoken yes can now answer a send or delete card. Other voices in the room can say yes (§ 7 accepts this for
  sends and large deletes, not for payment). The card stays visible and the caption says what happened.
- Voice processing may change the mic's level and character; the recognizer and the level-based endpoint
  thresholds need a live look.

## Needs a live check

AirPods (Bluetooth input: fallback on silence, the mode shown), a video or music playing while Atlas speaks and
while idle (no commands from it; media volume unchanged), a FaceTime/Zoom call (voice processing alongside the
call's own; who wins the device), interrupting Atlas mid-answer (stop latency, the next request carried), a send
card answered by voice ("yes", "no", something else twice), a configuration-change storm when voice processing
starts.

## Security pass 2026-12-24

- **B1 fixed (Atlas answering its own question).** The spoken question and re-ask contain no answer phrase
  ("Send ‘Happy birthday Anas, see you t…’ to Anas in Mail?"; the answer words are only in the caption, "Say
  “send it” or “cancel” — or click the card"). The utterance open while the question was spoken is cancelled when
  it ends (with echo cancellation too) and only an utterance opened after the question ended may answer
  (`AskedCard.endedAt` vs the utterance's start; a cut-off question ends at the cut). Every final offered as an
  answer is judged by `ReplyEcho` against the question and dropped when it is Atlas's own words.
- **B2 fixed (room / video / call saying "okay").** Only deliberate whole-utterance phrases that name the action
  answer yes: send cards "send it", "yes send it", "yes send" (+ es/fr/de/it/pt/nl), trash cards "delete it",
  "yes delete it" (+ the same languages); bare "yes / ok / okay / sure / yeah / go / sí / ja / да / 是" never do.
  With the raw mic (no echo cancellation) no spoken answer is taken: Atlas says "I can’t hear you clearly over the
  speaker — click Allow on the card." (the card's button is Allow) and the usual path refuses the submit.
- **B3 fixed (what is confirmed must be said).** A send's question names the recipient (the card's escaped,
  capped target; a target that only names a control — "Send", "Message body", … — means click only) and a
  30-character prefix of the text; a trash says the count from the trusted action line ("Move 14 items to the
  Trash?"); a delete control without a count is click only. Note: the card has no recipient field, so most
  Send-button cards are click only until the brain adds one.
- **MEDIUMs fixed.** The answer carries the card id (`answerCard(card, yes)` → `ConfirmCardModel.spoken(card:_:)`
  checks it). A card shown before listening was on (never asked) takes no spoken answer. `name_floor.submit` is
  not a voice rule. G-C1 now flags `.spoken(` on any receiver outside ConfirmDriver / ConfirmWiring and
  `answerSpoken(` outside ConfirmWiring / AppDelegate (planted meta tests). Barge-in needs ≥ 2 words not in the
  reply and ≥ 3 words in all, or a stop word ("stop", "cancel", "wait", "pause"); after the speech has ended only
  Atlas's own words are dropped in the 0.5 s tail. A fallback to the raw mic reported during the tail cancels
  the utterance and starts the 1 s grace at once (during speech the raw guard already drops everything). The
  spoken app name is the bundle's display name (NSWorkspace), the card's field only as a fallback.
- **Residual:** a message or recipient that itself contains "send it" makes the user's real "send it" look like
  echo (dropped, then re-asked, then cancelled): fails safe. Room reverb under 0.5 s after the question can reach
  the fresh utterance; echo cancellation, the echo judge and the phrase set cover it.
