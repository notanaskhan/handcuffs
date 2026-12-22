# 0063 — The menu-bar app starts in Live

**Status:** accepted (human decision 2026-12-22). Amends ADR 0058 (Live in the app) and spec US-6 / S-6 for
the menu-bar app only. The `hc` CLI is unchanged: dry-run by default, `--live` plus typed `go live`.

## Context

The human, told explicitly that this overrides CLAUDE.md's "Default to dry-run" rule, decided: "start in live,
and do it quickly i want to ship". Hold push-to-talk, speak, and the agent acts in their apps at once: no
Rehearsal step and no per-session click on the Live switch.

## Decision

- **Launch grant.** `LiveSwitchModel.launch()` makes one `LiveGrant` per launch, and `LiveWiring` hands it to
  `SessionHost.goLive` before the host's first spawn. F120's path is unchanged otherwise: the grant is still made
  only in `LiveSwitchModel` (G-L4), the spawn's `HC_APP_LIVE` marker is still the brain's only Live input (G-L3),
  and the brain still decides whether Live may start.
- **Standing grant.** The host keeps the grant for the session: a Stop (menu, task bar or double-Esc), a crash, a
  back-off, "Try again" or a saved model setup respawns Live. Nothing is stored (G-L6 now: no Live fact at all,
  the first-time explanation and its stored "seen" flag are gone), so quit and relaunch, or an app crash, come
  back Live from the launch grant.
- **Switch.** The menu item reads "Switch to Rehearsal…" / "Switch to Live…" and opens the panel. A press while
  Live is `goRehearsal` (no click rule: lowering); a press in Rehearsal is still gated by `LiveClick` (a real HID
  mouse-up in our own panel while ready). Rehearsal chosen there lasts until the next launch.
- **Model setup** may save in an idle Live session (its reload respawns Live); never while a task runs.

## What still stops or asks

- Live is refused by the brain (F120 `live_refused`) when the stop gesture is unhealthy (double-Esc tap not
  available, Input Monitoring missing, secure keyboard entry) or Accessibility is missing. The host then drops
  the grant and runs Rehearsal; the menu shows "In Rehearsal: Live needs …" and the panel the full reason. It is
  never counted as a crash and never retried by itself; the user's switch tries again.
- Double-Esc and the menu/task-bar Stop stop at once (stop byte first, then `stop`, then the watchdog), as before.
- Every action still goes through the brain's safety gate; the one-tap classes (pay, delete, send, quit, grant,
  high-risk apps) still ask. Hard-denied apps stay denied.
- A tree that reports Live without being spawned Live-capable is still stopped (`unexpectedLive`).

## Consequences

Review debt: merged without contract review, evaluator or security review (human 2026-12-22). Spec S-6/US-6 and
F120's feature text still describe Rehearsal-first; the planner should amend them to point here.
