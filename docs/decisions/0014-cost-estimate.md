# 0014 — Running cost estimate: dated price table and token sources

**Status:** accepted (F116, 2026-12-17). Contract: docs/sprints/F116.md and its Rev 2.

**Context.** Spec US-15 and the brief (4.4) ask for a running cost estimate per session that scales with
the number of agents, comes from a dated price table and is labelled as an estimate. Prices change and our
model ids are only in the table if someone checked them, so the design has to stay honest when it doesn't
know.

**Decision.**
- **Table:** `brain/hc/telemetry/data/prices.json` is read-only package data, checked in, and never fetched
  or written at runtime. Each row has the provider, the exact model id, input and output in USD per 1M tokens
  as decimal strings (`[0-9]{1,4}(\.[0-9]{1,6})?`, from above 0 up to 1000) or exactly `"unknown"`, an
  optional `max_input_tokens` (the top of the priced tier), optional `valid_from`/`valid_until` dates, a
  `checked` date that may not be in the future, and a `source` on the provider's own pricing page
  (`platform.claude.com`, `developers.openai.com` or `aistudio.google.com`). The loader (`telemetry.prices`)
  also refuses duplicate JSON keys, NaN/Infinity, overlapping windows, local/fake providers, more than 200 rows
  and files over 64 KiB. A broken table makes every estimate "unknown" and never blocks a run.
- **No estimate, never $0:** a custom host, a local model (ollama, lmstudio, vllm), a model that isn't in the
  table, an `"unknown"` row, a prompt past the row's tier, a row outside its dates and a broken table each
  give "unknown" (or "not estimated — local model") with a fixed reason. Matching is exact; there is no
  alias or family guessing. OpenRouter is never priced: the loader refuses an `openrouter` row, because its
  price depends on the upstream route. A turn whose estimate fails is counted as unknown, so the session
  total is never silently short. The line ends with "tokens provider-reported" or "tokens approximate".
- **Tokens:** provider-reported usage first; otherwise the F098 `est_tokens` for input and ceil(chars/3) for
  output, labelled "tokens approximate". Cached input is priced at the full input rate, so the estimate is an
  upper bound when a provider serves the prompt from its cache. Discarded and cancelled turns are counted,
  because the tokens were billed.
  - Anthropic (https://platform.claude.com/docs/en/build-with-claude/streaming, checked 2026-12-17: "The
    token counts shown in the `usage` field of the `message_delta` event are *cumulative*"): input =
    `input_tokens` + `cache_creation_input_tokens` + `cache_read_input_tokens`; output = the last
    `output_tokens`.
  - OpenAI (https://developers.openai.com/api/reference/resources/chat, checked 2026-12-17:
    "an additional chunk will be streamed before the `data: [DONE]` message ... the `choices` field will
    always be an empty array"): `stream_options.include_usage` is sent only by the `openai` adapter on
    `api.openai.com`. Input = `prompt_tokens`, output = `completion_tokens`.
  - Gemini (https://aistudio.google.com/api-reference/generate-content, checked 2026-12-17; the docs don't
    say whether streamed `usageMetadata` is cumulative, so the last valid one wins): input =
    `promptTokenCount` + `toolUsePromptTokenCount`, output = `candidatesTokenCount` + `thoughtsTokenCount`.
- **Display:** the run summary line `cost estimate (session[, N agents]): ~$X[ (per agent)] · prices as of
  <oldest checked date used>[ · tokens approximate]`, and a `cost` span in the timing log (integer
  `in_tokens`, `out_tokens`, `cost_musd`, `prices_date`, boolean `approx`; `cost_musd` is left out when there
  is no estimate). Display rounds half-up to $0.001 below $10 and to $0.01 from $10; a positive amount under
  $0.0005 shows "< $0.001". A table more than 30 days old adds a note once per session.

**Price evidence** (every page re-fetched 2026-12-17, raw page text, standard paid rates):
- https://platform.claude.com/docs/en/about-claude/pricing:
  - "| Claude Fable 5.2 | $8 / MTok | ... | $40 / MTok |" → `claude-fable-5-2` 8/40
  - "| Claude Opus 5.5 | $4 / MTok | ... | $20 / MTok |" → `claude-opus-5-5` 4/20
  - "| Claude Opus 5 | $5 / MTok | ... | $25 / MTok |" → `claude-opus-5` 5/25
  - "| Claude Sonnet 5.5 | $2 / MTok | ... | $10 / MTok |" → `claude-sonnet-5-5` 2/10
  - "| Claude Sonnet 5 | $2 / MTok<sup>3</sup> | ... | $10 / MTok<sup>3</sup> |" (footnote 3: "is now the
    standard price") → `claude-sonnet-5` 2/10
  - "| Claude Haiku 5.5 (for prompts up to 100,000 tokens) | $0.10 / MTok | ... | $0.50 / MTok |" →
    `claude-haiku-5-5` 0.10/0.50, `max_input_tokens` 100000
  - Tiers: "Claude 4.6 and later models (except Claude Haiku 5.5) ... include the full 1M token context
    window at standard pricing", so the Fable, Opus and Sonnet rows have no long-context tier. "Claude Haiku
    5.5 is priced by prompt length".
  - Model ids: the models overview row "Claude API ID | `claude-fable-5-2` | `claude-opus-5-5` |
    `claude-sonnet-5-5` | `claude-haiku-5-5`"; the model pages "Model ID: `claude-opus-5`" and
    "Model ID: `claude-sonnet-5`".
- https://developers.openai.com/api/docs/pricing (Standard, Short context): "gpt-6.3-astra $8.00 $40.00",
  "gpt-6.2-sol $2.00 $10.00", "gpt-6.1-terra $1.00 $5.00", "gpt-6-luna $0.10 $0.50". Tier: "use Short for
  requests with up to 272,000 input tokens, including cached input. Above 272,000 input tokens, Long rates
  apply" → `max_input_tokens` 272000 on each row.
- https://aistudio.google.com/docs/pricing (Standard, "Paid Tier, per 1M tokens in USD"):
  - `gemini-4-carbon`: "Input price Not available $4.00 Output price (including thinking tokens) Not
    available $20.00"
  - `gemini-4-neon`: "... $3.00 ... $15.00"
  - `gemini-4-hydrogen`: "Input price Free of charge $1.50 Output price (including thinking tokens) Free of
    charge $7.50" (the free tier really is $0; the row is the paid tier)
  - None of the three Gemini 4 lines carries a prompt-size qualifier, so none has a tier.
  - `gemini-3.8-flash`: "$0.75 through December 31, 2026. $1.50 starting January 1, 2027." and "$3.75
    through December 31, 2026. $7.50 starting January 1, 2027." → two rows with `valid_until` /
    `valid_from`
  - `gemini-3.5-flash-lite`: "$0.30 (text / image / video / audio)", "$2.50"
  - `gemini-3.1-flash-lite`: "$0.25 (text / image / video) $0.50 (audio)", "$1.50" → the text rate
  - `gemini-3.1-pro-preview`: the fetched text reads "$2.00, prompts 200k tokens" with the comparison symbol
    lost → `"unknown"` (not guessed)

**Not modelled:** prompt-cache reads and writes at their own rates, batch, fast/priority modes, Anthropic
`inference_geo` (1.1x), decision-model (F046) and speech costs. **Image input:** once F089/F074 send
screenshots, the approximate fallback undercounts because it counts characters only; provider-reported
usage includes image tokens.

**Consequences.** Someone must re-check the table: after 30 days every summary carries a staleness note, and
a passed `valid_until` drops the row. Adding a model is a reviewed data change with a quote and a date.

## F151 addendum (2026-12-17): decision-check model calls

- **Counted per job.** Decisions-model calls (F092) are booked under the job `decisions` next to `planner`;
  the session total includes them, and a priced line breaks them out (`planner ~$…, decisions ~$…`). A
  planner-only session prints the F116 line unchanged. Each call writes one `decision_cost` span.
- **Captured in the decider, priced in the session.** `ModelDecider` fills a `DecisionCall` (ids, names,
  counts) with plain attribute writes and hands it to a sink that only appends. Pricing, metering and the
  span run in `Session.flush_costs`, after the gate returns (turn end, before each cost line, and at
  close), so the gate's 400 ms check pays nothing and a cost failure can't change a decision.
- **Still-running calls.** A call whose decider hasn't finished stays pending across normal flushes; only
  the final flush at session close books it as unknown (`decision_unfinished`), and never twice. More than
  256 pending calls book one `too_many_pending` unknown. A total is never silently short.
- Timed-out and cancelled calls are priced like F116's cancelled turn (approximate when the provider
  reported no usage); "decision-model costs" moves out of **Not modelled**.
