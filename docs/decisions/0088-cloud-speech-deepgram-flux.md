# 0088 — Cloud speech: Deepgram Flux first, zero retention, on-device kept

**Status:** accepted (human direction 2026-12-24, docs/general-agent.md § 3 item 3 and § 6: "Cloud speech: yes …
Send audio only after on-device voice detection hears speech. Keep the on-device option … I'll add the key to the
Keychain myself."). Built 2026-12-25 on branch `cloud-stt`; not merged, no live check yet.

## Context

On-device Apple speech (SpeechAnalyzer, ADR 0016) misses names and app names and only ends a turn on silence.
§ 6 wants streaming captions and end-of-turn detection based on meaning. Deepgram Flux is a streaming model with
turn events built in (StartOfTurn / Update / EagerEndOfTurn / TurnResumed / EndOfTurn), keyterm prompting and a
per-request opt-out of the Model Improvement Program (`mip_opt_out=true`: Deepgram keeps no audio or transcript).
AssemblyAI stays a candidate behind the same interface.

Docs checked 2026-12-25: https://developers.deepgram.com/docs/flux/quickstart,
https://developers.deepgram.com/reference/speech-to-text/listen-flux (models incl. `flux-general-en-v1.5`, query
parameters incl. `keyterm`, `mip_opt_out`, `eot_threshold` default 0.7, `eager_eot_threshold` off unless set,
`eot_timeout_ms` default 5000; client messages `CloseStream`, `ForceEndTurn`, `Configure`; server `Connected`,
`TurnInfo`, `FatalError`), https://developers.deepgram.com/docs/keyterm (≈50 terms; $0.0013/min extra),
https://developers.deepgram.com/docs/the-deepgram-model-improvement-partnership-program, and
https://developers.deepgram.com/docs/audio-keep-alive (Flux rejects KeepAlive: we rely on WebSocket pings).
Billing is per second of audio streamed.

## Decision

- **Setting.** routing.toml `[stt] provider = "deepgram"`, `mode = "on_device" | "cloud"` (default `on_device`:
  nothing is sent). Optional `model` (default `flux-general-en-v1.5`; any listed Flux model), `key_env`
  (`HC_DEEPGRAM_*`, default `HC_DEEPGRAM_KEY`), `eot_threshold` (0.5–0.9), `eager_eot_threshold` (0.3–0.9, not
  above eot), `eot_timeout_ms` (500–10000). No `base_url`: the host is fixed (`api.deepgram.com`). The key lives
  in the Keychain item `handcuffs-deepgram`; the app passes it to the brain as `HC_DEEPGRAM_KEY` only when the
  file says `mode = "cloud"` (and no custom `key_env`).
- **Interface.** `hc.providers.stt_stream` (`StreamingStt.start(keyterms) -> SpeechStream`: `send`, `end_turn`,
  `events`, `close`; closed event kinds partial / eager / resumed / final / error). Flux is
  `hc.providers.stt_flux`; AssemblyAI would be one more adapter behind it.
- **Zero retention.** Every Flux URL carries `mip_opt_out=true`; there is no setting to remove it (tested).
- **Only after voice detection.** The brain's `listen{start}` carries `stream: true` (protocol v1.23) only when
  the route streams and the tree isn't in Private mode (`hc.audio.stt.check_stream`, the stt.py rule, checked
  again before every socket opens). The client streams only then, only while the utterance is listening (never
  when listening is off), never in its own Private mode, and only once its on-device pause detector has heard
  speech: `audio_begin` (keyterms), then 80 ms base64 PCM16 16 kHz frames starting with ~300 ms of pre-roll,
  then `audio_end` at the commit. The client never opens a network connection (HCAudio's guardrails stand); the
  brain makes the one connection.
- **Bounded, never starving the heartbeat.** The client's `CloudAudioSender` holds at most 50 frames (4 s); a
  new frame beyond that drops the oldest (reported in `audio_end.dropped`); it never blocks the audio thread,
  and it holds off while the bridge has more than 256 KiB unwritten. The brain's `CloudSpeech` queue is bounded
  the same way.
- **Keyterms.** Installed app names (the app catalog) and, only while Contacts is already granted, up to 15
  contact first names; at most 50, each one line of 1–40 characters. Collected by the client (it owns the
  catalog and the Contacts store), checked again by the wire schema and the brain. Never logged.
- **One pipeline.** Flux `Update` → `heard{partial}`; `EagerEndOfTurn` → a partial plus `EarlyPlan.stable` (the
  early-start settle wait is skipped); `EndOfTurn` → the utterance's final. A cloud end of turn that comes while
  the client is still listening ends the client's utterance (`listen{end}`, as a second press), so meaning-based
  end of turn ends commands. `hc.app.voice_cloud.CloudMerge` keeps exactly one final per id, before the terminal
  `mic`, so the app's settle, follow-ups, early start and echo filter are unchanged.
- **Silent fallback.** The on-device recognizer keeps running for every streamed utterance. Partials come from it
  until the cloud speaks; on any provider error (no key, connect failure, FatalError, a dropped socket) or no
  cloud final within 1.5 s of the on-device final, the on-device final is used. Nothing is shown or spoken.
- **Lifetime.** One provider socket per tree, opened at the first `audio_begin`, kept across hands-free
  utterances, closed 12 s after the last audio, and with the tree.
- **Disclosure.** The menu says "Speech: Deepgram (cloud) — while you talk, your audio and app and contact names
  are sent to Deepgram, which is asked not to keep them" whenever routing.toml would make the brain stream (any
  `key_env`; the existing status-line pattern of the model line). `mic.speech = "cloud"` (app channel 1.16)
  marks each streamed utterance, and the listening caption shows "· cloud".
- **Dependency.** `websockets==17.4` (PyPI 2026-10-30, pure-Python fallback, cp314 macOS wheels;
  https://websockets.readthedocs.io/en/stable/reference/asyncio/client.html), only in `hc.providers`. Opened with
  no proxy from the environment, no compression, no redirects (a subclass returns every redirect as an error,
  so the key in the handshake header never follows one), 64 KiB max message, pings every 5 s.

## Consequences

- Speech audio leaves the Mac in cloud mode, only while the user is talking to an open utterance. Private mode,
  listening off, or `mode = "on_device"` send nothing.
- Cost: per second streamed (only speech plus 300 ms pre-roll per utterance, then the socket idles ≤ 12 s,
  which sends no audio) plus the keyterm surcharge.
- A cloud end of turn can end a command earlier than the client's 1.2 s / 2.2 s pause rules. Follow-ups still
  join the task (ADR 0086).
- Not yet done: a live check with the human's key (latency, accents, names, noise, and that `mip_opt_out` and
  keyterms are accepted as sent); an AssemblyAI adapter; a caption marker for cloud utterances (the app decodes
  `mic.speech` but shows only the menu line).

## Security pass (2026-12-25)

- **H1 (fixed):** a cancel, stop or failure no longer flushes audio. The client's tap `abandon()`s (no `audio_end`),
  its sender purges every queued item of that utterance, and the brain's relay calls `CloudSpeech.abort(utt)` on
  any non-commit terminal and on an Esc: queue cleared, stream closed, no final.
- **H2 (fixed):** a new utterance whose predecessor has no final yet gets a fresh stream (the old one is detached
  first, so its late EndOfTurn is dropped); a kept stream drops events from turns at or before the last final.
- **MEDIUMs (fixed):** audio is taken only for the relay's open utterance that it asked to stream; `[stt]` is
  re-read at each press, so switching to `on_device` stops streaming without a restart; the menu line shows for
  any `key_env`; wording says "asked not to keep"; the caption marks cloud utterances; keyterms re-check Contacts
  access at every begin; a frame after the idle close restarts the worker; the merge's backstop drops the
  oldest entry instead of all.
