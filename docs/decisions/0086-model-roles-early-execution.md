# 0086 Model roles, escalation, acting on partial speech, speed report

Status: accepted, 2026-12-25 (docs/general-agent.md § 6 "act on partial speech", § 8 "models").

Models (platform.claude.com/docs/en/about-claude/models/overview and the computer-use tool's supported list for
`computer_toolset_20260801`, both read 2026-12-25): current are Fable 5.2, Opus 5.6, Sonnet 5.6, Haiku 5.5; all
listed defaults below support the toolset (so do Haiku 4.5 `claude-haiku-4-5-20251001` and Opus/Sonnet 5.5).

## 1. Roles
- Code asks for a role; `routing.toml [roles]` (hc.providers.roles) maps it: `fast` (default `claude-haiku-5-5`:
  the asked read of the user's words), `planner` (default `[planner] cu_model`, else `claude-sonnet-5-6`: the
  computer-use loop), `recovery` (default `claude-opus-5-6`, effort `medium`), `escalate_after` (1-5, default 2).
  Absent table: defaults; today's files keep working; `[roles] planner` wins over `cu_model`.
- The recovery provider is the planner's connection and pooled client with another model (`for_role`).
- Escalation (hc.cu.escalate): after `escalate_after` consecutive batches that failed (a step errored, was
  refused or denied, or the last step changed nothing; a user pause doesn't count) the recovery model takes the
  task for the rest of it, at most once per task; the next task starts on the planner. It starts a fresh
  history (fresh screenshot, the task, a fixed "an earlier attempt got stuck" note): another model's thinking
  blocks aren't replayed to it.
- Reporting: one cost line per role (`planner: cost ...`, `recovery: cost ...`); `cu_end` carries `role` (the
  role the task ended on, closed set), `escalated`, `recovery_turns`, `recovery_cost_micro_usd`; totals sum both.
  Opus 5.5/5.6 and Sonnet 5.5 are priced in hc.cu.cost (cache reads 5 %, writes 1.25x).
- Addressed-to-Atlas stays app-side (PTTModel.addressedToAtlas): a brain-side fast-role classifier needs a new
  app-channel message, not cheap here. Backlog.

## 2. Act on partial speech
- When the early opening (ADR 0076/0077: stable partial or speech pause) gets a reply whose batch, a trailing
  `task_done` aside, is only opening steps (hc.cu.early_gate: `launch`, `open_url`, `space_left/right`, `window`
  full_screen / exit_full_screen; at most 3; never a toolset member, `spotlight`, `paste`, `media`, `files`,
  `ask_user`), it runs at once (hc.cu.early_act). Human: "while I'm speaking, only open apps, tabs and pages".
- No bypass: each step goes hit-test -> gate -> ticket -> client like any step (hc.cu.calls.Runner), on an
  ordinary session for the front app built like a task's (hc.session.early_session: the tree's switch, Live
  state and act sender, the next task epoch, its own app catalog). `EarlyRunner` posts only on a plain `allow`;
  a card, hold or heads-up stops the early run (nothing asked early). The asked words are empty.
- Only in a Live tree with no task running or queued; a stop or double-Esc stops it like any step.
- The matching task adopts the results (steps, timing) and never runs that batch again. A different final
  (key mismatch) or an older opening waits for a step in flight to land (never cancelled mid-step, at most
  10 s), then starts from a fresh screenshot; what was opened stays (accepted by the human). If nothing was
  posted early the task runs the batch itself.
- `cu_end.early_ms`: how long before the task started (the final transcript, i.e. end of speech) the first
  early action landed; `first_action_ms` is then 0. `early_steps`: steps that ran early.

## 3. Speed report
`make speed-report` (hc.cu.speed_report): p50/p90 end of speech -> first action per role (early actions count
as negative), pass rate (the run's `end` is `done`), cost per task, and per-step hit+act time by route (custom
tool, pixel click, other pointer, keyboard), from ~/Library/Logs/handcuffs/steps-*.jsonl. Read-only, local.
Baseline on this Mac before this change (264 vision tasks, 2026-12-23..25): first action p50 2257 ms, p90
4143 ms; pass 54 %; 1.11 ¢/task; custom tool steps p50 461 ms, pixel clicks p50 77 ms, keys p50 61 ms.

## 4. Fixes found on the way
- Two batches in a row without a step crashed a vision task ("internal error": `progress.steps` was
  overwritten with the task's step count, so the turn's step delta went negative into `again_note`).
- The run loop's no-progress trail never saw computer-use progress, so every vision task ended "I kept trying
  the same steps" after 3 continuation turns. A batch whose steps all ran and moved the screen now resets it
  (and an escalation gives the recovery model its own budget).

## Security pass 2026-12-25
- HIGH (raw partials): the relay's partials skip the app's filters (Atlas's own voice, room audio, stop words),
  so the early ACTION (the read-only opening is unchanged) now starts only from the settle timer, never from
  `warmed` (the speech pause), only on a partial `early_plan.act_ok` accepts (settled, at least 3 real words,
  no hold or stop word: stop, cancel, wait, pause, don't, no, not, never mind, undo, listening), and never
  while Atlas is speaking or within 1.5 s after. The app tells the brain: **app channel 1.15** `speaking{on}`
  (exact bool), sent by PTTModel's `speaking` (PTTWiring forwards it; no refusal shown when no tree). Atlas
  starting to speak cancels an early run between steps. The guard is re-checked when the reply arrives.
- M1: an Esc, a new press or other words cancel an early run before its next step (`early_act.Cancel`).
- M2: an early `open_url` is a site's front page only (no path beyond `/`, no query, no fragment).
- M3: a task that posted a send-class step (a send rule fired or noted) never escalates
  (`send_hold.posted`).
- M4: the early session gets the route's decisions job; a cancel marks it replaced and halts it, as a task
  scope does (only hc/cli/app_tasks.py builds TaskScopes, guardrail G-R5, so it does those two steps itself).
- M5: a mismatch or drop cancels a still-acting early run, then waits for every such run (`_settling` list)
  before the task's fresh screenshot.
- M6: an exception after a post halts the rest and still reports the batch as ran (never re-run); a failing
  session close never loses the result.
- M7: early steps count toward the run's step cap.

## Needs a live measurement
Early-opening hit rate and `early_ms` on real speech; whether opening steps land before the end of speech
(p50 target < 1 s end of speech -> first action); escalation rate, recovery pass rate and cost; whether the
3-turn fix changes pass rate on long tasks.
