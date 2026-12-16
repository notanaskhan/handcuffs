# 0005 — Unknown Anthropic stream events are ignored, undecoded, and still counted

**Status:** accepted (F085, 2026-12-16)

**Context.** The F085 contract first said any event name outside the known set is an error. Anthropic's docs say otherwise, checked 2026-12-16:
- Streaming: "new event types may be added, and your code should handle unknown event types gracefully" (https://platform.claude.com/docs/en/build-with-claude/streaming).
- Versioning: within one `anthropic-version`, Anthropic may "add new variants to enum-like output values (for example, streaming event types)" (https://platform.claude.com/docs/en/api/versioning).

If unknown names were errors, any harmless server-side addition would break every turn.

**Decision.**
- These names are handled: `message_start`, `content_block_start`, `content_block_delta`, `content_block_stop`, `message_delta`, `message_stop`, `ping` and `error`. Any other `event:` name is skipped.
- A skipped event's data is never JSON-decoded, logged or put in an error. Since nothing reads it, malformed or hostile data there has no effect.
- Skipped events still pass through the shared core (`providers/http_stream.py`), so they count against the 1,000-events-per-feed cap and the total deadline. A flood of unknown events fails the turn the same way any other flood does. Both are tested, and neither the error nor the timing log contains the data.
- What stays strict:
  - an event with no `event:` name is an error;
  - a known name whose data `type` differs is an error;
  - an unknown `stop_reason` is an error. That value decides whether a turn ended well, so guessing would be unsafe.
- Unknown `content_block_delta` types are skipped like thinking, signature, input-JSON and citations deltas. Only `text_delta` carries planner text.

**Consequences.**
- New Anthropic event types don't need a release.
- If a future event ever carried text the planner needs, it would be silently dropped. The planner would then see a short or empty response and fail its own parse, rather than acting on something unexpected. That is the safe direction.
- Gemini (F086) has no named events, so this choice doesn't carry over to it.
