# 0013: Capability checks (image support, latency probe, slow-model warning)

**Status:** accepted (F089, 2026-12-17)

**Context.** Phase 3 adds vision for opaque apps (F074/F075). A frame sent to a text-only model is wasted at
best. At worst it is screen content sent somewhere for nothing (S-14). Local models are often too slow for
the step targets, and the user should see that as a number (US-15). Contract: docs/sprints/F089.md and its
rev 2.

**Decision.**
- **Image support: config, then provider metadata, else unknown. Unknown means no.**
  - `vision = true | false` in a model job's table in routing.toml (`[planner]`/`[decisions]` only) always
    wins; `false` beats the provider.
  - Otherwise the provider's own declaration, only where an official API exposes one (checked 2026-12-17):
    - Anthropic `GET /v1/models/{id}` gives `capabilities.image_input.supported`
      (https://platform.claude.com/docs/en/api/models/retrieve).
    - OpenRouter `GET /models` gives `data[].architecture.input_modalities`. The reference lists Bearer auth as
      required, so the key is sent (https://openrouter.ai/docs/api/api-reference/models/get-models).
    - Ollama `POST /api/show` gives a `capabilities` array containing `"vision"`
      (https://docs.ollama.com/api-reference/show-model-details).
    - LM Studio `GET /api/v1/models` gives `models[].capabilities.vision`
      (https://lmstudio.ai/docs/developer/rest/list).
    - OpenAI's Model object, Gemini's Model resource and vLLM's `/v1/models` declare no modalities
      (https://developers.openai.com/api/reference/resources/models,
      https://aistudio.google.com/api-reference/models). They are unknown unless the config says so.
  - No hard-coded model lists: they go stale.
- **The lookup is narrow.**
  - It goes only to the job's own host, through the job's pool-issued client, never an ad-hoc client.
  - It sends the key exactly as the adapter does, follows no redirects, and is bounded at 2 s.
  - The response must be an identity `application/json` body of at most 8 MiB. Types are checked at every
    level, a duplicate entry means unknown, and only one bool is kept.
  - The model is percent-encoded as one path segment. `.`, `..`, an empty name and control characters mean
    no request.
  - It runs from `hc check`, or lazily the first time a job needs vision; concurrent callers share one
    lookup.
- **One choke point.**
  - `stream_turn(..., image_support=)` refuses any request with images unless it has a supported verdict
    for that provider and model. The refusal is `VisionRefused` (not a `ProviderError`) and comes before the
    provider is asked.
  - A guardrail allowlists every `.stream(` call and `getattr(x, "stream")` under brain/hc and bench/.
  - `ImageSupport` can only be made by `hc.providers.vision`.
  - `hc run` maps the refusal to exit 16, with a fixed message.
- **Latency probe.**
  - One fixed request through `stream_turn` (system "Reply with the single word ok.", prompt "ok", 8 output
    tokens, no images, a fixed app). Its signature has no parameter for content.
  - It measures TTFT and total on the injected clock, after warming the job's pooled connection, so the
    number matches a real turn. It writes its own `probe_ttft` and `probe` spans.
  - It runs only on demand (`hc check`), **never at `hc run` start**: no start-up cost, no tokens spent
    unasked.
- **Time per step is at least the probe's total.** The probe answers in a few tokens, so this is a lower
  bound. The targets:
  - planner 3.5 s: the spec section 7 p95 for "end of speech -> first action" with a cloud planner
    (docs/spec.md:124);
  - decisions 0.4 s: the decision check's own timeout (`brain/hc/decide/check.py:28`); a slower model just
    times out and the agent asks.
  - `hc run` prints the warning at start only from a fresh cache entry.
  - Results and the warning live in `providers/latency.py`; only `providers/probe.py` sends anything. A
    guardrail (tests/guardrails/no_probe.py) keeps every session/ and cli/ file except
    `session/check_once.py` and `cli/check_cmd.py` from importing `hc.providers.probe` or naming
    `probe_latency`.
- **Cache: `~/Library/Caches/handcuffs/model-checks.json`.**
  - Entries are keyed by provider, model and `sha256(base_url)[:16]`: no URL, key or key env name.
  - TTLs: image verdicts 24 h, latency 1 h.
  - **Trust:** vision refusal is a capability and UX check, not a safety boundary: the gate still decides
    every action. So the cache is trusted to the same level as routing.toml (our uid, not group- or
    world-writable), with no HMAC.
  - A cached `supported` counts only when provider, model and base-URL hash all match.
  - A timestamp more than 300 s in the future is stale.
  - Any wrong type, unknown value, extra field or duplicate entry means the whole cache is ignored.
  - Each write prunes stale entries and keeps the newest 64, so it stays under 64 KiB. The file is replaced
    atomically (a 0600 temp file in a 0700 directory, then renamed).
  - Config overrides and unknown verdicts are never cached.
  - `hc check` writes once, at the end, so a Ctrl-C (exit 130) writes nothing.

**Consequences.**
- Gemini, OpenAI and vLLM models can't take images until the user sets `vision = true`. That is deliberate:
  fail closed.
- **Same-uid trust (security review LOW 5, accepted).** Any process running as the user can write the
  cache, just as it can write routing.toml. Such a process can make a model look image-capable, but only for
  that exact provider, model and route. This is accepted for three reasons: the refusal is a capability
  check, not a safety boundary; the same process could already set `vision = true`; and the gate is
  unaffected.
- **Verdicts are bound to their route (security review MEDIUM).** `ImageSupport` carries the job and the
  base-URL hash. `stream_turn(..., image_support=, job=)` compares both with the job it was given and with
  the adapter's own `url_hash`. So a verdict for one host, or for the planner, can't be spent on another
  host or on the decisions job.
- **Encoded base paths.** Endpoint and metadata paths are built from the base URL's encoded path
  (`raw_path`), so an encoded `%3F` or `%23` stays in the path; any error while building the lookup request
  means unknown. A metadata object with a key given twice means unknown.
- **Defence in depth in the adapters' `_prepare` is not added.** An adapter can't see the verdict without
  a side channel. Instead the `.stream` guardrail pins every allowed use to its file and enclosing function
  and flags aliases, so `stream_turn` stays the only way in.
- **Hand-offs:**
  - F074/F075 must call `Capabilities.ensure_vision(job)` before capturing a frame, and pass the verdict to
    `stream_turn`.
  - Done after F108 merged: the cache reads and writes through `core/owned_file` (owner, mode and
    extended-ACL checks, atomic rename).
  - Merge order with F034: both edit `session/run_once.py` and `session/run_text.py`. Exit 15 is F034's
    `EXIT_STOPPED` and 16 is this feature's `EXIT_VISION`.
