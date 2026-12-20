# 0038 — Per-step observe, exact re-verify and stale re-plan

**Status:** accepted for the build (F050 + F051, 2026-12-18). Contract: docs/sprints/F050.md, Rev 1 and Rev 2
(evaluator approved Rev 2). Evaluator verdict on the build and the security review are pending. Supersedes
ADR 0008's "Re-verify tolerance" paragraph (only that paragraph).

## Context

Spec B-2 says reachability is checked right before every step and never cached (finding 15). Spec B-8 says
every element is re-verified right before acting, and a changed one is refused and re-observed.

F049 built the client's last line: ladder row 12 (F179's `PreActReach`, fresh per act) and row 14 (the target
re-resolved by fingerprint in a fresh walk, exactly once). The brain still observed only once per planner
turn. A turn's later steps could therefore act on a view that was seconds old, and a `stale` refusal simply
ended the run.

ADR 0008 had planned a tolerant re-verify (bucket ±1, comparing `FingerprintInput` fields) for F037/F058. F049
chose exact equality instead (F025 security MEDIUM).

## Decisions

### 1. A fresh observe before every act step (armed Live)

**When it runs.** `Session.submit` / `submit_confirmed` call `StepCheck.run` (hc/session/step_check.py) after
the hold wait and the session's own refusals, and before the gate and any ticket. It covers:
- every action whose verb becomes a client act needing the app on screen: tap, put, keys, scroll, pick;
- `launch` is excluded, because its app is expected not to be running;
- after a wait (ask, wait, any confirm card), every app-touching action (F179 (c)).

**What it is.** One full observe through the session's Sender, with no reuse window and no cache.

**What it checks, in order:**
1. An observation arrived.
2. Reach is ok.
3. Same bundle, same pid as the turn, and a gen newer than the judged one.
4. After a wait only: the judged focused fingerprint.
5. For a targeted action: the judged target fingerprint is present exactly once. Matching is by fingerprint,
   never by ref.

**Outcomes:**
- `deny.unreachable` ends the run with the existing reach line and exit 4. The code is kept in
  `session.unreachable` for F053/F055.
- `deny.stale_target` re-plans (decision 4).
- `deny.recheck_failed` ends the run with exit 11, or exit 6 when the client was lost.
- A target missing from a **truncated** walk is `recheck_failed`, because absence isn't proven. A twin is
  still stale.
- The client's own `refused/unreachable` now ends the run with exit 4 too. This changes F049, where it was
  exit 11.

**A pass adopts nothing.** The ticket still names the turn's judged gen and fingerprints, and the client still
runs rows 12 and 14. The brain check adds a layer; it never replaces the last line. The language, pid and
shown table stay the turn's. (Amended by ADR 0056: a put whose fresh observation shows its own target as the one
focused element takes that as its `focus_fp`.)

**Confirm steps get two observes.** A confirm step is observed once before the gate (whether it will be held
is only known after the gate) and once after the card (F179's re-check). The user's wait lies between them, so
they are never merged. An `ask`/`wait` followed by a step needs one: that step's observe also applies the
focus rule.

**Rehearsal and unarmed Live** don't do this. Their output and message counts are unchanged.

### 2. Protocol v1.4: `observe.step`

`observe.body.step` is a required boolean:
- `false` for the turn's observe, `hc observe` and every re-plan turn;
- `true` for step observes and the F179 re-check.

A step observe answers as usual but does **not** write the client's `StepRecords` entry or replace
`verified`; only its gen counts toward the highest gen issued. The client's row 11 (frontmost unchanged) and
row 12 (the verified launch) therefore keep comparing against the **turn's** observation. A switch to another
app, or a relaunch, between the turn and the step is refused (`focus_changed` / `unreachable`) and can't be
laundered by the step observe. This was the coordinator's decision of 2026-12-18 (F051 note).

### 3. Re-verify is exact

The client matches the judged fingerprint exactly and uniquely in a fresh walk (`ActWalk.rows`, the same
`Walker` and `Fingerprint` as the observe service). A move inside the 8-point bucket keeps the fingerprint;
one point across a bucket edge reads `stale`, and the run re-plans from a fresh look.

Tolerant matching is rejected: it would widen what a hostile app can alias to (a twin one bucket away) for a
rare, recoverable case. ADR 0008's "Re-verify tolerance" paragraph is superseded, and `Fingerprint.swift`'s
doc comments now say re-verify is exact and unique.

- **F037:** the ticket's fingerprint stays the exact identity.
- **F058:** range insert re-verifies through row 14 like every targeted op. It has no separate comparison.
- **F142:** replay re-resolution keeps its own descriptor fallback. That maps a stored fingerprint to a
  current ref for a replay step's *planning*. It isn't the act-time re-verify: replay acts still pass row 14
  exactly.

### 4. Stale re-plan, bounded

The triggers are the client's `refused/stale` and the brain's `deny.stale_target`; nothing else re-plans.
When one fires:
- The turn's remaining lines are dropped.
- `end_turn()` clears the outbox, resolver and barrier.
- A fixed line is printed: `the screen changed before step n; looking again (k of 2).`
- A full new planner turn follows: new observe, new prompt, new provider call, new `TurnId`.

The new prompt carries one fenced note made of fixed text and two integers:
- `n`: the 1-based index of the stopped action among the turn's input-verb actions;
- `m`: the run's verified acts so far, across all turns.

At most `MAX_STALE_REPLANS = 2` re-plans happen per run (F067's "2 retries"). The third stale ends the run with
a fixed line and exit 11.

A stop is checked before the re-plan, and so before its observe and its provider call. The timing line prints
once per planner turn that runs to its end; the cost line prints once per run.

### 5. No stale observation reuse

Every observe of an `hc run` shares one `GenFloor`. The inbox is drained before each request, and only an
observation with a gen above the floor is taken; the client's `GenCounter` only grows. A late or duplicated
observation never answers a later step or re-plan.

## Costs and budget

Each act step adds one observe. Its budget is the spec § 7 observe target: **p50 ≤ 150 ms, p95 ≤ 300 ms**.
"Brain overhead per step ≤ 40 ms" excludes it, because the time is client walk and transport.

- **Timeout:** 2.25 s (250 ms budget plus 2 s grace), held under the per-agent lock. A stop still wins.
- **Offline:** the timing log shows one `observe` span per step, naming its action
  (tests/unit/session/test_step_reach_live.py).
- **Real numbers:** p50/p95 over 50 step observes on FixtureApp in Live are recorded here and in
  docs/benchmarks.md at batch B. Over budget is a stated deviation, never a silent pass. The lever is a
  reach-only observe (proposal P1, a protocol minor bump).

## Known re-plan driver

The fingerprint includes the window title (ADR 0008 field 2). Apps that mark an edited document in the title
(TextEdit's "— Edited") change every fingerprint after the first edit. The next targeted step goes stale and
the run re-plans; with the cap of 2, a multi-edit task can end early.

Proposal P3 (progress.md): an `hcfp3` format that strips the edited-state suffix, or drops the title for
single-window apps.

## Residuals (for the security review)

- **A re-plan after verified steps could repeat an effect** (e.g. type twice). Mitigations:
  - the note's done-count;
  - the gate judges every new action afresh (confirm classes ask again);
  - no grant, ticket, outbox entry or held decision survives `end_turn` (tests/unit/session/test_replan_stale.py).
- **The step observe is a full walk.** It sees what the turn saw, but nothing from it reaches a prompt: the
  re-plan turn takes its own observe.

## Sources

No new dependency or Apple API. The client reuses `Walker`, `Fingerprint` (CryptoKit `SHA256`, ADR 0008) and
`Reach`.
