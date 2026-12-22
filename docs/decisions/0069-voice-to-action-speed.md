# 0069 — Voice to action speed: planner thinking off, cached system prompt, fewer looks, pause warm, 600 ms endpoint

**Status:** accepted for the `speed` branch (human 2026-12-22: "from voice to action the execution of task is super
slow"). Merged without deep review (human 2026-12-22). Amends ADR 0068 (tap-to-start endpoint 800 → 600 ms) and
F090 (warm connections).

## Context

The human's timing log for 2026-12-22 (read-only, ~80 planner turns): observe p50 121 ms, prompt 3 ms, **ttft p50
1408 ms (max 4387)**, inference p50 1537 ms, warm p50 239 ms, bring_forward ~200 ms. The planner is
`claude-sonnet-5-5` with no `thinking`/`effort` set, i.e. adaptive thinking at the default effort `high`. The prompt
said "look after a line that changes the window", so most tasks spent one model call per step. Per-task timelines
also showed the first request waiting ~190 ms for a second `HEAD` warm at task start: the press's warm is seconds
old by then, and its connection was not reused (the second warm took a full connect).

## Docs checked (2026-12-22)

- Adaptive thinking: https://platform.claude.com/docs/en/build-with-claude/adaptive-thinking
- Effort: https://platform.claude.com/docs/en/build-with-claude/effort
- Migration guide (Claude Sonnet 5.5: `thinking: {"type": "disabled"}` is a 400; `{"type": "between_tools"}` is the
  lowest setting, no extended thinking, accepted only at effort `high` or below, no other field inside `thinking`;
  Opus 5.5 / Fable can't disable thinking; Haiku 4.5 rejects `effort`):
  https://platform.claude.com/docs/en/about-claude/models/migration-guide
- Prompt caching (GA, no beta header; prefix match tools → system → messages; Sonnet 5.5 minimum 512 tokens; a
  prefix under the minimum is silently not cached; `cache_read_input_tokens` shows hits; pre-warming with
  `max_tokens: 0` is only worth it for large prefixes): https://platform.claude.com/docs/en/build-with-claude/prompt-caching
- Models overview (current ids: `claude-sonnet-5-5`, `claude-haiku-4-5`):
  https://platform.claude.com/docs/en/about-claude/models/overview

## Decision

1. **Planner thinking off, effort low, by default** (`hc.providers.anthropic_thinking`). For the `[planner]` job
   only, an Anthropic route without `thinking`/`effort` gets `thinking = "off"` and, on a model that takes
   effort, `effort = "low"`. "off" is per model: Sonnet 5.5 `between_tools`; Opus 5 / Sonnet 5 / Opus 4.7–4.8
   `disabled`; Opus 5.5 and Fable send nothing (can't be disabled; low effort is the lever); unknown models send
   nothing. Opt back in: `thinking = "on"` (and `effort = "high"` for exactly the old behaviour). `off` with
   `xhigh`/`max` where the API rejects it fails at start-up (RoutingError). `[decisions]` keeps the model's
   defaults (no safety-check behaviour changes).
2. **Prompt caching.** The fixed system prompt goes as one text block with `cache_control: {"type":
   "ephemeral"}` (`cache_system = true`, default). The screen table, task and notes stay in the user message,
   after the breakpoint. The system prompt is ~3.8k chars (~1k tokens), above Sonnet 5.5's 512-token minimum.
   No pre-warm request (the prefix is small; the docs say skip it then).
3. **Fewer model calls.** The prompt asks for every sure line in one reply, a `look` only when the window will
   change before the next line (new tab/window, a load, a menu/dialog), and `done` at the end of the same reply.
   The gate and F067/F050 are unchanged: a line after a structural change is still refused `deny.plan_stale`
   and re-plans (test: `test_one_reply_with_many_lines_keeps_the_stale_check`); a failed step still re-plans.
4. **Overlap.** The voice relay warms the route again when the client reports `finishing` (the speech pause),
   and the pool skips a warm whose last `ok` warm finished under 1.5 s ago (`WARM_FRESH_S`), so the task's own
   warm no longer makes the first turn wait for a second HEAD. Speculative planning on the early-finalised
   transcript and pre-observing during speech are **not** built (see below).
5. **Endpoint 600 ms** (`EndpointConfig.tapToStartEndpoint`, was 800). Test: a 500 ms breath mid-sentence never
   commits; 600 ms of quiet does.

## Expected live effect (estimates from the log above, not measured live)

| change | before | after (est.) |
|---|---|---|
| endpoint | 800 ms after speech | 600 ms (−200) |
| first-turn wait for warm | ~190 ms | ~0 when the pause warm's connection holds (else the connect moves into ttft: no loss) |
| ttft per planner call | p50 ~1.4–1.9 s (adaptive, effort high) | ~0.5–0.9 s (no thinking, effort low) |
| cached system prompt | 0 | ~50–150 ms less prefill per call after the first (≈1k of 3–4k input tokens) |
| model calls, "open youtube in a new tab" | 3 (cmd+t·look / put·return·look / done) | 2 (cmd+t·look / put·return·done) |

First visible action after speech ends: ~3.0 s → ~1.3–1.6 s. A 5-step task: ~10–12 s → ~3–5 s (plus real page loads).

## Not done / follow-ups

- Speculative planning on the early transcript needs the brain to start a turn before the app sends `task`, and to
  reuse that turn's own observation and session tag when the final matches (the prompt holds a per-session tag
  and the screen, so a byte-identical prompt can't be rebuilt later). Est. gain 200–300 ms more. Needs a protocol
  note (app `task` ↔ utterance id) and a planner decision.
- The endpoint is a code constant; a user setting needs plumbing to `hc-client` (its environment is scrubbed).
- Fast route option: `claude-haiku-4-5` as planner (`effort` must stay unset; no adaptive thinking). Likely
  ~2× faster to first token and cheaper, but weaker at reading long element tables and following the action
  grammar; not the default without the human.
- Gemini/OpenAI routes keep their own thinking defaults.
