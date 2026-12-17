# 0019 — Brain-side STT over OpenAI-compatible transcription endpoints

**Status:** accepted (F095 build, 2026-12-17; contract rev 2)

**Context.** Q8 puts the default speech-to-text in the client (on-device `SpeechAnalyzer`, F093) while the
brain "still routes the STT job and owns cloud/whisper.cpp-server adapters". Protocol v1 carries only text
(`transcript` C→B); no message carries audio, and the brain has no microphone. Contract:
docs/sprints/F095.md.

**Decision.**
- **Adapter first, wiring later.** F095 builds the `[stt]` routes (`openai`, `whisper_cpp`), the adapter and
  the `hc.audio.stt.transcribe_utterance` choke function, tested with fake PCM only. Moving utterance audio
  from the client to the brain is a protocol change (new C→B message, size budget under the 4 MiB line cap,
  client capture, Private-mode refusal on the client) and is proposed as its own feature.
- **One request shape for both servers:** non-streaming `POST {base}/{path}` multipart with exactly
  `model`, `response_format=json`, optional `language` (ISO-639-1) and `file` = an in-memory WAV
  (16 kHz mono PCM16, fixed name `audio.wav`). `path` is a closed set (`audio/transcriptions`, `inference`).
  We encode the multipart body ourselves so the request is byte-for-byte golden and no library path can read
  a file. No `prompt` field ever (it would be a way for screen text to leave). Streaming is not used:
  OpenAI doesn't support it for `whisper-1` and whisper.cpp has none; revisit after benchmarks.
- **Limits:** 60 s of audio (1.92 MB, under OpenAI's 25 MB), 64 KiB response, connect 5 s / read 15 s /
  total 20 s by default; strict JSON (`text` must be a string, duplicate keys and NaN refused), text
  normalised (controls → space, `Cf` removed) and capped at the wire's 4000 code points.
- **Host and key rules are F088's:** same host only, `allow_custom_host` for anything unusual (labelled,
  disclosed, treated as leaving the Mac), no key to a local host unless `send_key_locally` (whisper.cpp
  only), env keys only, read per call. The whisper_cpp "any local host" rule is `[stt]`-only
  (`LOCAL_PROVIDERS` unchanged). whisper.cpp has no auth, so a remote whisper.cpp (https, behind the user's
  proxy) needs `HC_WHISPER_CPP_KEY`, sent as a Bearer token.
- **Private mode keeps speech on this Mac.** `transcribe_utterance` takes `private_app` keyword-only with no
  default and refuses any route that leaves the Mac (cloud or custom host) before the adapter is touched.
  The brain knows from `Session.private_app` (`hc run --private`, fixed for the session). A usual-host local
  whisper.cpp server stays allowed. The check judges the real destination: the Router issues a sealed
  (route, provider) pair, the adapter derives leaves-the-Mac from its own config, and a pair whose two views
  disagree is refused in any mode before a request.
- **Model hosts and the speech host are disclosed separately** (`model_destinations()`,
  `speech_destination(private=)`); `hc check` lists model hosts only.
- **Disclosure on choice, not on use:** a cloud `[stt]` adds "Your recorded speech is sent to <host> for
  transcription." to the start-up line even before audio is wired (S-14 is about choosing a cloud model).
- **Audio never touches disk or logs** on our side (guardrail `no_audio_io`). Server-side handling is the
  server's: whisper.cpp writes a temp file only with `--convert`, which WAV input doesn't need.

- **Where it lives.** `providers/stt.py` (types, `stt_usual_host`), `providers/multipart.py` (WAV +
  multipart, pure), `providers/stt_parse.py` (strict parse, pure), `providers/stt_openai.py` (config +
  adapter), `providers/routing.py` (`SpeechRoute`, `stt()`, `model_destinations()`,
  `speech_destination(private=)`), `audio/stt.py` (`transcribe_utterance`, `SttRefused`). An HTTP `[stt]` route
  keeps its config in a separate `JobRoute.stt_config`; `JobRoute.connection` is whichever config a route has
  (the pool and the host/local checks use it), so F089's metadata lookup and check cache, which read
  `adapter_config`, stay model-jobs-only. An openai planner and an openai `[stt]` on the same base URL share
  one pooled client.
- **Timeouts.** Any timeout (httpx connect/read/pool, or the `total_s` deadline) leaves as a
  `ProviderTimeout`, so the span says `timeout`; the deadline's message is "transcription took longer than
  the total deadline", httpx's is "timed out".
- **Only the sealed pair reaches the adapter** (security review): `provider_for("stt")` never returns the HTTP
  adapter, and a guardrail refuses loads of an adapter's private `_call`/`_send` from outside. In Private mode
  a leaving `[stt]` is labelled `speech: off (Private mode)`. `total_s` is capped at 120 s.
- **Refusal spans.** `mismatch` and `private_mode` write one `stt_request` span with outcome `refused`;
  `on_device` writes none (no request was possible).

**Consequences.** Configuring a cloud or whisper.cpp `[stt]` changes labels and disclosure now, but speech
still runs on device until the audio wire feature lands. A new `stt_request` span measures each request.
The `stt_choke` guardrail keeps `transcribe_utterance` the only caller of `.transcribe`.

**Sources (2026-12-17).** https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create ·
https://developers.openai.com/api/docs/guides/speech-to-text ·
https://github.com/ggml-org/whisper.cpp/blob/master/examples/server/README.md (v1.9.6) ·
https://www.python-httpx.org/api/ (httpx 0.29.0) · https://www.rfc-editor.org/rfc/rfc7578
