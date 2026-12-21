# 0054 — Streaming dispatch: a reader task, one in-order consumer, and a stream failure ends the turn after the lines that ran

**Status:** accepted for the build (F066, 2026-12-18).
- Contract: docs/sprints/F066.md with Rev 2 (evaluator approved).
- The contract's security review was CLEAR, with LOWs L1–L6 folded into the build.
- The evaluator's verdict on the build and the build's security review are pending.
- Supersedes, for planner turns only, the F085/F030 rule "partial turns are never dispatched" (F030 contract
  step 4, the B-14 deviation).

## Context

Spec B-14 says a planned action runs as soon as its line of the plan arrives. Plan § 7 says that while line
N runs and verifies, the model is still streaming line N+1. F030 buffered the whole planner turn before it
dispatched anything. It did that so a truncated, failed or inconsistent stream would discard the turn whole.
The cost was a full turn of model time before the first act.

## Decisions

### 1. A reader task and one consumer

`hc.session.turn_feed.TurnFeed` runs a reader task. The reader feeds `stream_turn` into `TurnStream` (F011)
and puts each complete line on a queue as soon as it exists. `run_once._turn` is the only consumer. It takes
one line at a time, in `line_no` order, and runs it through exactly the path it ran before:
- stop check;
- `parse_line`;
- `to_action`;
- `Session.submit`;
- F061 settle;
- F183 card;
- `_ended`.

It doesn't take the next line until all of that has returned.

**What the reader can touch.** The reader never acts, prints or logs, and never sees the Session. It gets
only:
- the provider request;
- the session's `DispatchLedger`;
- a cost-record callable.

A static guardrail (`tests/guardrails/test_turn_feed_static.py`) pins this. Its import allowlist accepts two
additions beyond the contract's list, both reviewed:
- `collections`, for the queue's `deque`;
- `hc.providers.anthropic_events` and `hc.providers.gemini_events`, only for their fixed `STOPPED` constants,
  which tell the provider's own stop (`End.refused`, security L1) by comparison.

**Why a task, not a lazy pull.** Pulling the stream only when the consumer wants the next line would be
simpler and deterministic. But it would make `inference` cover the act time, and stop provider timeouts
measuring the provider. With a task, the reader never waits for the consumer: the queue is capped
(256 lines, 256 KiB) and fails closed. So `ttft`, `inference`, the idle timeout and the timing line's
`planner` value (request → stream end) keep their meaning.

### 2. When a line is complete

A line is complete when `TurnStream` emits it:
- its newline arrived;
- every earlier chunk arrived;
- the ledger accepted it once.

The trailing unterminated text becomes a line only at a clean end of stream. A truncated chunk's text is
never fed: truncation is decided before the chunk is split. Lines of spaces and tabs only (the parser's
blanks) are numbered, but never queued.

### 3. A stream failure ends the turn after the lines that ran

These are the stream failures:
- truncation;
- a provider error;
- the provider's own stop (`refused`, recognised only by comparing with our adapters' fixed `STOPPED` text);
- an inconsistent stream (TurnAborted/LineConflict) or a cap;
- an internal error.

What happens:
- **Ordering.** A failure is recorded by the reader. Every line still queued is dropped, and no line is taken
  after it. An act already written completes and settles normally.
- **What is printed.**
  - With no line run, the turn ends with today's fixed line.
  - Otherwise it ends with "turn ended: … after {n} line(s) ran; nothing after that ran.", which carries
    integers only.
  - Either way, exit 11.
  - A refusal, or any failure after lines ran, also leaves a `turn_end` JSON record of ids, the closed kind and
    the count.
- **Order of checks.** A line's own outcome (stale, failed, refused, declined) is evaluated before the feed is
  asked again, so the first ending in consumer order wins.

**A refusal or truncation known only at `message_stop` (named for the security reviewer).** In the main
adapter (Anthropic, F085), the truncated chunk and a refusal arrive only at `message_stop`. By then the lines
before them may all have run. "Cut off (output limit) after n line(s) ran" is therefore the normal truncated
outcome, not a corner case.

This is accepted, because buffering gave no line any gate protection:
- **Each line is gated alone.** The gate judges one action against the turn's observation, and no stage looks
  ahead at the lines after it. The ticket chain (S-1), the F050 step check, the F049 act-send order and the
  F183 card apply to each line exactly as before.
- **Stop still works at every line.** The consumer checks the stop after every wait for a line, before
  parsing. The act sender's "no await between the stop check and the write" is untouched.
- **The rest is dropped.** Every line after the failure point is dropped.
- **What F085/F030 protected against** was a half-written plan being run. Per-line gating plus the drop
  covers it. A half-written *line* is never run (decision 2), and the lines that did run were each complete,
  well-formed and judged on their own.

**Why dropping the remaining lines is safe (security L6).**
- Nothing depends on a later line running. Every gate stage decides one action from the turn's observation
  and from what was already decided (risk memory only looks backward). No decision assumes that a later line
  of the turn will run.
- A partial sequence was already possible before F066: a stop, a failed or refused act, a stale re-plan, a
  declined card or a re-check refusal all ended a turn part-way through, and F034/F049/F050/F183 handle that.
  A stream failure is one more way to end part-way. It ends the same way, and F067/F068 re-observe and
  re-plan from the screen as it is.

### 4. Every way out closes the feed

There is one `TurnFeed.aclose()`. `_turn` calls it in a `finally` and before printing the timing and cost
lines.

It first does every synchronous step:
- marks the feed closed;
- cancels the reader;
- closes the turn in the ledger.

Only then does it wait for the reader, with `asyncio.wait({reader}, timeout=close_s)`. `close_s` is
`2 × CLOSE_TIMEOUT_S + 0.05 s`. It never uses `asyncio.wait_for` on the task (security L4): `wait_for`
cancels and then waits the cancel out, so a provider slow to close would hold the turn.

**A reader still running is abandoned.**
- **Pricing.** `aclose` prices it at once, with the tally so far. It does this in a `finally` around the
  bounded wait, so a cancel of `aclose` itself still prices it (build security review L3). A once-flag makes
  the reader's own later pricing a no-op, so there is one cost record per planner call (F116).
- **Its outcome.** A done-callback added in `start()` retrieves and discards whatever the reader ends with,
  so nothing from it is ever logged (security L5).

A cancel of the turn task (a stop, or F185's task-scope cancel) runs the same `finally`. So the provider
stream is closed through the reader's `contextlib.aclosing(stream_turn(...))`, as F034 and F185 expect.

### 5. Measurement

The existing `parse` span is recorded once per content line: agent, turn, app, the action id when there is
one, `ms`, and `ok`/`error`. Its timestamp marks when the line was taken, so line → act latency is the
`dispatch` start minus the `parse` timestamp. No new span name is added, and no text is recorded.

## Consequences

- The first act starts while the model is still streaming, instead of after the whole turn.
- Rehearsal prints the same events in the same order, just earlier.
- **What streaming changes for existing tests.** Tests that relied on "a failure after complete lines
  discards the whole turn" now put the failure before the first newline (today's exact line). Gated siblings
  assert exactly which lines ran. The F034 test step 1 test now checks that nothing of lines 4 on is planned.
  It no longer checks that nothing at all is planned.
- `plan_stale` between queued lines (F092) is not wired here. F067 owns it (REQUIRED note, main `3c12d37`).
  Staleness exposure is the same as with F030's buffered dispatch: every line of a turn was always planned
  against one observation.
- A refusal being terminal for retries (security L2) is F067's.
