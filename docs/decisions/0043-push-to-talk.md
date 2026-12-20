# 0043: Push-to-talk: a Carbon hold key in the app, capture in the client, transcripts through the task bar

**Status:** proposed (F102, 2026-12-18). Contract: docs/sprints/F102.md (Rev 1, Rev 2, Rev 3, Rev 3.1;
evaluator-approved). Builds on ADR 0032 (session trees), ADR 0036 (the task bar), ADR 0016 (on-device
speech), ADR 0010 (warm connections) and ADR 0039 (reserved shortcuts). Superseded in part by ADR 0051
(F185): a press while a task runs opens the mic; the final transcript replaces the task.

## Context

Spec US-1 lets the user hold a push-to-talk key and say a task. B-16 asks that the model connection warm up
while the user is still speaking.

The parts already in place:
- The menu-bar app (F101) supervises one `hc session` tree and never links `HCAudio` (G-A1).
- The task bar (F180) owns the one place a task is submitted from the app.
- The client (F093) has an on-device `ListenController`, not yet wired.

## Decisions

### 1. Where each part runs

| Part | Process |
|---|---|
| Hold key, mic indicator, the one permission request | app |
| Capture and on-device speech | client (`HCClient/VoiceWiring.swift`, built in `VoiceLive.swift`) |
| Relay and warm-up | brain (`hc.app.voice`, `hc.cli.warm_route`, `hc.session.voice_support`) |
| Turning a transcript into a task | the app's task bar (`TaskBarModel.submitVoice`, the same private submit as typing) |

The brain never starts a task from a transcript. Only the app's `task` does that.

Rejected alternatives:
- **The brain runs the transcript itself.** That is a second way into `AppTasks`, and it skips the app's target
  rule and its submit rule.
- **Audio in the app.** That breaks G-A1 and ADR 0032.
- **The client registers the key.** The client has no app event target, and the setting lives in the app.

### 2. The key

Carbon `RegisterEventHotKey` is used for both pressed (`kEventHotKeyPressed` = 5) and released
(`kEventHotKeyReleased` = 6) events. The references are in the MacOSX 27.3 SDK, `CarbonEvents.h`:
- the event constants at :4693 and :4715;
- `typeEventHotKeyID` on `kEventParamDirectObject` at :4685 and :4707;
- `RegisterEventHotKey` at :15484 and `UnregisterEventHotKey` at :15521. Neither is deprecated.

How the two shortcuts share it:
- There is one handler, and it dispatches by the event's `EventHotKeyID` through the pure `HotkeyDispatch`
  (signature 'hctb'; id 1 is the task bar, id 2 is push-to-talk).
- F180's handler did not check the ID, so a second registration would have swallowed the other key's events.
- Registration is per role: `register(_:id:onPress:onRelease:)` and `unregister(id:)`.

Presets:
- **Push-to-talk:** ⌃⌥V (the default), ⌃⌥⌘V, ⌃⌥⌘M, and None.
- **Key codes:** these are V = 9 and M = 46. They are disjoint from the task bar's (Space = 49, T = 17) and from
  Esc (53).

Validation:
- One validator covers both keys. It refuses Esc, the other role's key code, a key with neither ⌘ nor ⌃, and ⌘Space
  or ⌃Space.
- The other role's key is read through a closure on every validation.
- The task bar starts first. On a conflict, push-to-talk gets no key.

Storage and reserved keys:
- Settings store a second key, `HCPushToTalkHotkey`, and only a preset is accepted from it.
- `HCInput.ReservedShortcuts` lists the three presets, so an agent `keys` act for them is refused with `wrong_app`.

### 3. The wire

**Brain ↔ client v1.7** (lockstep minor 7; F050, F053 and F058 hold minors 4–6). The renumber rule is in
`protocol/CHANGELOG.md`.
- `listen{utterance_id, op}`, brain → client.
- `listen_status{utterance_id, state, reason}`, client → brain.
- Closed enums only. There is a reason if and only if the state is `refused`.
- `listening`, `finishing` and `max_duration` are not terminal. Each id gets exactly one terminal state, and the
  client, the brain and the app each drop a second one.
- The utterance id is minted by the app (`utt_` + 20 characters) and travels unchanged. `ListenController` gains
  `begin(id:)`, and `onStatus` now carries the id.

**App channel 1.2** (first merge wins; F109, F153 and F185 renumber after it):
- `listen{id, op, app}`, app → brain.
- `mic{id, state, reason}`, brain → app.
- `heard{id, final, text}`, brain → app.

**`heard` reverses 1.1's "no free text" rule, for this one message only:**
- it carries the user's own transcript back to the user;
- the text is untrusted and shown only after `AppText.sanitise`;
- it is cleaned again by `TaskInput` before it can become a task;
- neither side logs it.

**`mic` replaces F101's plan of putting the mic state in `state`.** `state` is phase-sequenced and drives
`SessionHost`. Mic reports are per utterance and frequent, and must not disturb phase handling.

### 4. The indicator

- `opening` from the press, `listening` and `finishing` from the client's reports.
- It goes `off` only on a terminal report, a press refused locally, or the tree being gone. No timer turns it off.

The watchdog re-arms on every client report for the active id:
- 10 s from the press until `listening`;
- 36.5 s after `listening` (backstop plus finalize plus margin);
- 4.5 s after `finishing` or `max_duration`.

On expiry it sends `listen{cancel}`. If nothing ends the utterance within 2 s, it calls the menu's Stop. A
client test pins these numbers to `ListenConfig.standard`.

### 5. Submitting

- **The press asks the task bar's `SubmitRule` first.** Until F185 lands, a running task refuses the press with
  its fixed line and the mic never opens. This deviates from launch.md 4.1b (coordinator decision 2026-12-18), and
  F185 owns what a press does while a task runs.
- **The target is captured at the press,** like the task bar's shortcut.
- **The final arrives before `finished`.** `submitVoice` is exempt from the "Already listening" refusal; typed
  submits are not.
- **Empty finals are dropped,** and so is any final after a cancel.
- **Closing the bar cancels the utterance.**
- **A transcript never answers, approves, arms or consents.**

### 6. The microphone permission

- The client reads the permission only (`AVAudioApplication.recordPermission`).
- The app asks once, only on a press, in `HCMenuBar/MicAccess.swift`:
  - `AVAudioApplication.requestRecordPermission(completionHandler:)`, macOS 14.0+, `AVAudioApplication.h:119`,
    https://developer.apple.com/documentation/avfaudio/avaudioapplication/requestrecordpermission(completionhandler:)
  - Info.plist gains `NSMicrophoneUsageDescription`
    (https://developer.apple.com/documentation/bundleresources/information-property-list/nsmicrophoneusagedescription).
- Whether the client's capture is covered by the app's grant (TCC responsibility) is checked in batch B (MB1). If
  it isn't, that is F104's to solve.
- **The audio-input entitlement (fix-mic-entitlement, 2026-12-18).** `sign.sh` signs with the hardened runtime
  (`--options runtime`). Under it, tccd refuses to prompt for the microphone unless the signature carries
  `com.apple.security.device.audio-input`. Batch B MB1 found the prompt never appeared, and tccd logged "requires
  entitlement com.apple.security.device.audio-input" then "Policy disallows prompt for Sub:{dev.handcuffs.app}".
  - `app/Support/HCMenuBar.entitlements` holds exactly that one key, `true`. `sign.sh` passes it with
    `--entitlements` in every mode, so F158's Developer ID path inherits it. No sandbox, no `cs.*` runtime
    exception, and no other resource access. `test_sign_script.py` pins the file, the argv, and a real ad-hoc
    signature (`flags=0x10002(adhoc,runtime)` plus exactly that entitlement).
  - Apple: *Hardened Runtime*, Resource Access (https://developer.apple.com/documentation/security/hardened-runtime);
    *Audio Input Entitlement* ("may record audio using the built-in microphone and access audio input using Core
    Audio", Boolean, macOS 10.7+,
    https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.device.audio-input).
    Both read 2026-12-18.
  - **hc-client needs nothing.** SwiftPM's linker signs it ad-hoc without the hardened runtime
    (`flags=0x2(adhoc)`; the debug build carries only `get-task-allow`), and tccd judges the responsible process:
    the log's subject is `dev.handcuffs.app`, not the client. If the client is ever signed with the runtime (F159
    or F160 bundling it), it needs the same single entitlement, or the tree must stay attributed to the app. That
    is F158/F159's to check.

### 7. Warm-up

Each app-tree task builds its own route, so the brain holds the route a press built until the next task for the
same app takes it (`WarmRoute`).
- **Order:** `listen{start}` goes to the client first, then the route is built and warmed (planner, then
  decisions).
- **Only issued clients:** a route is held only if every client in its pool was issued by the pool.
- **A press for another app,** or a task for another app, closes the held route.
- **Closing:** the held route also closes after 60 s unused and when the tree ends.

The `[stt]` route is read once at tree start, and nothing reads a file at press time. The three results:
- `on_device`: voice works;
- `not_on_device`: refused with `stt_not_on_device`;
- `unavailable` (no file or a bad file): refused with `routing_unavailable`.

## Residuals

- Carbon may not deliver a release in every case: a modifier released first, Secure Event Input, or a held key
  repeating. Batch B checks these (MB5, MB9). A lost release is ended by the client's 30 s cap and the watchdog.
- Audio played from the speakers is transcribed like the user's voice (MB7). It only ever becomes task text, which
  the gate still judges.
- Modifier-only and Fn keys need Input Monitoring and are out of scope.
- Endpointing while the key is held belongs to F094.
