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
  never counted as a crash; the user's switch tries again. (Amended 2026-12-22, below: a passing refusal is now
  retried by itself.)
- Double-Esc and the menu/task-bar Stop stop at once (stop byte first, then `stop`, then the watchdog), as before.
- Every action still goes through the brain's safety gate; the one-tap classes (pay, delete, send, quit, grant,
  high-risk apps) still ask. Hard-denied apps stay denied.
- A tree that reports Live without being spawned Live-capable is still stopped (`unexpectedLive`).

## Consequences

Review debt: merged without contract review, evaluator or security review (human 2026-12-22). Spec S-6/US-6 and
F120's feature text still describe Rehearsal-first; the planner should amend them to point here.

## Amendment (human 2026-12-22): a passing refusal resumes Live by itself

**Context.** Live case 2026-12-22 18:21: at launch the Live arm was refused (`stop_gesture`: the double-Esc tap
wasn't healthy, Input Monitoring granted, most likely Secure Event Input on in another app). A minute later
secure input was off, but the app stayed in Rehearsal with "Live needs Input Monitoring" and a task ran as
"Would open Google Chrome". The human wants the app to just work in Live.

**Decision.**
- **A pause.** A Live refused for `stop_gesture` or `unavailable` (never `not_trusted`) is a pause
  (`HCAppCore/LivePause.swift`), unless the user chose Rehearsal in the panel (`Snapshot.rehearsalChosen`, set by
  `goRehearsal`, cleared by the next grant). `secureTyping`: Secure Event Input is on in some app (the app reads
  the system switch at each publish, `HCMenuBar/SecureTyping.swift`; the same one the client's stop tap reads).
  `resumable`: secure typing off, the Rehearsal tree ready and reporting no `live_block` (the brain already
  re-reports its tap mirror on every tap change, F120 `tap_changed`).
- **Resume.** On a `resumable` snapshot the switch model asks for Live with the same `LiveGrant` path as the
  launch (`LiveSwitchModel.autoResume`; G-L4 unchanged: grants are still made only there, taken only by
  `goLive`). At most 3 automatic asks until Live is confirmed on again (`Snapshot.liveConfirmed`: the brain
  reported `mode: live`, i.e. armed; a Live-capable tree's spawn alone never resets the count, security review
  HIGH), so a refusal that keeps coming back can't respawn trees in a loop. A task sent while still `resumable` asks again (`resumeForTask`, no cap: one per user task).
- **Tasks while paused** are never run as Rehearsal silently. Secure typing on: refused with "Live is paused
  because another app has secure typing on…". Resumable: refused with "Live was paused. Turning it back on now:
  send that again in a moment." and Live is asked for. The task is not kept: nothing runs later by surprise
  (e.g. after a Stop). A spoken task shows the line in the caption.
- **Menu.** "Live paused: another app has secure typing on (a password field). Live resumes when it's off." for
  secure typing; the Input Monitoring line only when the tap is still blocked without secure typing.

**Unchanged.** The brain still decides: no Live without Accessibility and a healthy stop tap (TapWatch refusal,
then the client's own check at `arm`). Double-Esc and Stop unchanged. Accessibility missing and the user's own
Rehearsal are never resumed. The client→brain heartbeat still reports only ok/unhealthy/absent; the app tells
secure typing apart by reading the system switch itself (no protocol change). Guardrails G-T4 and F035's
"secure input is read in one file" now allow `HCMenuBar/SecureTyping.swift` (read only).

**Review debt.** Merged without deep review (human 2026-12-22); one security-reviewer pass (HIGH fixed: the
count reset on the spawn-time Live indicator; LOWs open: while paused there is no "stay in Rehearsal" choice
short of a Live round trip then the switch, and a Stop while paused is followed by the automatic resume once the
cause is gone, like a Stop in Live keeps the grant).

