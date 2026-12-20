# 0051: A new task replaces the running task: a per-task cancel, not a stop

**Status:** proposed (F185, 2026-12-18). Contract: docs/sprints/F185.md (Rev 1, Rev 2, Rev 2.1 and the build
notes; evaluator-approved). Builds on ADR 0032 (session trees), ADR 0033 (the Live act path and tickets),
ADR 0036 (the task bar), ADR 0037 (the bring-forward hold) and ADR 0043 (push-to-talk). Supersedes in part
ADR 0036 item 7 (the busy rule) and ADR 0043's "a running task refuses the press".

## Context

The human decided (launch.md L18, 2026-12-17) that a new typed or spoken command while a task runs replaces
that task. Live stays on; double-Esc and the Stop button still end everything, Live included (spec S-6, S-7).
Until now the task bar refused a submit while a task ran, and push-to-talk refused the press.

## Decisions

1. **A replacement is a task cancel, never the global stop.** The brain's `TaskScope` (hc.session.task_scope)
   cancels one task synchronously, at the moment the new `task` is accepted (the cancel instant):
   - the task's Session is marked replaced and halted: tickets revoked, claim released, resolver cleared,
     unsent acts dropped;
   - its progress feed is muted (its counts stay for the result);
   - its confirmations are cancelled `replaced`, never approved;
   - its turn is cancelled.

   The StopSwitch flag, its hooks (the run's disarm), the client latch and Live are untouched.
2. **Nothing that can't run cancels anything.** These never cancel the running task:
   - an empty, whitespace-only or control-only text;
   - a refused submit in the app;
   - an open mic (a typed task then is still `busy`);
   - a push-to-talk press on its own.

   Only a final transcript sent as a `task` replaces the running one. A B that later fails at resolve, route or
   build has still cancelled A: the new command is the user's intent to stop A, and stopping is the safe
   direction.
3. **A task epoch on the wire (protocol v1.9).** Every `act` and `bring_forward` carries `task_seq`, covered by
   the ticket MAC. `task_cancel{task_seq}` raises the client's per-agent fence on receipt. Every act or
   bring-forward at or below the fence is refused `replaced` with zero posts, whether it was in flight, queued
   or replayed. An effect already running stops at its next re-check; a single AX write is atomic and finishes.
   The fence only rises, survives a re-arm, and is per agent.
4. **The client releases and acknowledges.** These steps run on the shared act/observe queue, after any act
   in flight and any observe already received:
   - the agent's held input is released without sealing the ledger. An up that still fails after one retry is
     the global stop;
   - on the bring-forward queue, the agent's hold is ended under the `bring_back` rules. Input within the
     3 s stop grace before the cancel is the replace gesture and is forgiven. `runner.abort()` is never called,
     so the next task can still bring an app forward;
   - then `task_cancelled{task_seq, released, failed, hold}` is sent. The brain sends no turn-end `bring_back`
     for a replaced task: the client owns the hold.
5. **Ordering.**
   - The replaced task's result (`stopped`, reason `replaced`) comes before the next task's `working`, with
     no `ready` in between.
   - The next task's first observe is sent only after the old turn has unwound and the ack has arrived.
   - Each observe drains the inbox first, so a late observation of the old task never answers the new one.
6. **Fail closed.** If either of these happens, the brain makes the global stop (`replace_timeout`) and the
   next task never starts:
   - no clean ack within 2 s (`REPLACE_ACK_S`; the client's bounded release is about 1.2 s at worst);
   - `failed > 0`, or a client whose hello lacks `task_cancelled`.
7. **`hc run` never replaces.** It has no input while a run is in flight. `task_seq` is always 1 there, and
   it never builds a `TaskScope` (guardrail G-R5).

## Consequences

- Revoking A's tickets uses the one global decision ledger epoch. With several agents, replacing one agent's
  task would also make another agent's undispatched decisions unticketable. That fails safe; the multi-agent
  work makes the epoch per agent.
- App trees are Rehearsal-only until F120. The fence and `task_seq` are built and tested now, and F120 inherits
  them. The Live manual check (batch B MB5) waits for F120.
- In Rehearsal a turn's lines appear together once its stream ends (B-14), so a task replaced while it runs
  has shown no would-do lines yet.
- App channel 1.3: `result.reason` gains `replaced`, valid only with `stopped`.
