# 0037 — Bring-forward through the gate, held in front until the turn ends

**Status:** proposed (F053 contract Rev 3, 2026-12-18). Accepted when F053 passes. The human decision below is
already made; the rest is the design that implements it.

## Context
- ADR 0001 said: bring the app forward briefly, give focus back, then act from behind. F052 built that engine.
- With Stage Manager on, giving focus back parks the target in the strip again. Since F179, the window-server
  stage evidence then reads `off_stage`, so a turn could never act after a bring-forward (F053 contract R1).
- Plan § 5.1 step 2 says the brain asks the gate for a bring-forward because it is an action (a focus change).
  The ticket issuer could mint a `bring_forward` ticket from an act decision, which the gate never judged as a
  focus change.

## Human decision (2026-12-18, R1)
**Keep the target on stage until the task ends. Give home back at turn end and on every stop path.** Today
`hc run` is one task, which is one turn.

## Decisions
1. **The gate judges a focus change.** It does this through a runtime-only verb, `bring_forward`, with intent
   `focus_change`.
   - The planner can't produce this verb.
   - The gate decides it like any other action: hard-deny, labels (Reads), scope and claims, Private mode,
     always-confirm, risk and the name floor all apply.
   - A new stage, `FocusChangeStage`, asks first when the agent's "ask before bringing apps forward" toggle is
     on (default off: Q11).
2. **Each decision mints one kind of ticket.** A focus decision mints only a `bring_forward` ticket, and an act
   decision mints only an `act` ticket.
3. **The bring step, then the hold, then the restore step** (client engine):
   - The **bring step** activates the target and waits for reach.
     - On `ok` it writes one `HoldRecord` and returns.
     - On any other result it restores at once, as F052 does.
   - There is **one hold per process**.
   - The **restore step** is a single bounded step with a hard cap of 650 ms. It activates home only if all of
     these hold:
     - both per-app reads positively show the target in front;
     - home is the same live instance;
     - Secure Event Input is off;
     - no switch away was seen during the hold.
   - Otherwise it leaves everything alone and reports a closed reason. It never activates a third app and never
     retries.
   - The F052 path that brings forward and restores in one go stays, for `hc-bring-check` only.
4. **"In progress" means the bring step and the restore step only, never the hold.** This applies to
   `inProgress`, the shared `FocusLease` and F054's typing hold, so acts run during the hold.
5. **Restore points.**
   - **Brain:** `run_turn` sends `bring_back` from a `finally` on every exit, before the run disarms.
   - **Client, on its own:** a stop, `disarm`, any end of Live (including the sleep gap and a lost tap), peer
     loss and signal exit.
   - **Restore is not gated:** it can only act on the `HoldRecord`, it is idempotent, and it ignores foreign or
     unknown requests.
6. **Protocol v1.5** (lockstep minor 5; v1.4 is F050's `observe.step`).
   - `bring_forward.hold`, covered by the MAC.
   - `bring_back {action_id}` (brain to client).
   - `bring_back_done {action_id, status, reason, return_us}` (client to brain), with a closed reason enum and
     no bundle ids.
7. **Disclosure.**
   - The CLI line goes out before the write, and says the app stays in front until the task is done.
   - The overlay notice is shown when the client announces `overlay`.
   - The `bring_forward` span carries `focus_change`; there is a new `bring_back` span and a per-app counter.
   - `home_bundle_id` is dropped as soon as it arrives.

8. **Tighter release rules (evaluator re-review).**
   - Restoring needs both per-app reads **and** a positive system-wide focused-app read naming the target. The
     target app can lie about its own `AXFrontmost`.
   - Any switch away or user takeover seen since the hold began is sticky: the release then leaves everything
     alone (`user_moved`), even if the target is front again.
   - The hold is bound to the Live period and the connection.
   - Restore is capped at 650 ms (see the F053 contract, Rev 3 § 3.1).
   - `left_alone` reasons are a closed set: `user_moved`, `secure_input`, `home_gone`, `unknown_front`.
9. **Takeover (human decision via coordinator, R5 option (a)).**
   - The existing listen-only stop tap marks the hold as moved on any user key down. Mouse down is also watched,
     if the docs confirm that needs no new permission.
   - Our own posted events are excluded by source pid.
   - After a takeover, remaining acts are refused `focus_changed`, the turn ends and the release leaves things
     alone.
10. **Counting.**
    - Bring step: `return_us: 0` means "activated, not yet restored". `focus_change = (return_us != null)`, and
      that is exactly what the per-app counter and the `bring_forward` span count (for F099).
    - Restore step: `bring_back` span, with `focus_change` true iff `restored`.

## Consequences
- **Hold duration** is bounded only by the turn's own timeouts: planner first chunk 15 s, idle gap 10 s, act
  result 4.5 s, confirm card 30 s, observe grace 2 s, and any stop. There is no turn-level wall-clock cap yet
  (F068).
- **Residual:** a client crash or `kill -9` while holding leaves the target in front, because no process is
  left to restore it.
- Acts run with the target in front. F049's row 11 holds because the step was observed with the target in front.
- **R4.** While the target is held, the user's own keystrokes go to it. This is disclosed. F054 (typing hold and
  takeover) owns the follow-up.
- The spec and plan need wording changes (B-2, B-3, plan § 5.1 step 2, ADR 0001 § 3). They are proposed to the
  planner in progress.md, not edited here.

## Sources
- The F052 measurements are in ADR 0024 (Evidence). This ADR adds no new API: activation and the frontmost reads
  are F052's.
- The 650 ms cap is built from F052's budgets:
  - two per-app reads of 50 ms each;
  - the activation ladder;
  - `returnBudget` 200 ms;
  - `settle` 100 ms;
  - one in-flight read past the 500 ms start deadline.

## Takeover sources (F053 build, checked 2026-12-18)
- **The hook.** `StopController.onUserInput` runs on the existing listen-only session tap (`RealTapBackend`,
  `.cgSessionEventTap`, `.listenOnly`).
  - It fires for every non-auto-repeat key down and every left or right mouse down whose
    `eventSourceUnixProcessID` is not the client's own pid.
  - The client points it at `HoldSlot.noteTakeover()`, which marks the hold only while one exists.
- **`eventSourceUnixProcessID`.** Apple's page says "Key to access a field that contains the event source Unix
  process ID" (macOS, Mac Catalyst).
  https://developer.apple.com/documentation/coregraphics/cgeventfield/eventsourceunixprocessid
  - The page doesn't say what a `postToPid` event carries. The client ignores an event only when the field
    equals its own pid; anything else counts as the user (the safe side: the turn ends).
  - Batch B step B6 checks that an act's own `keys` step doesn't trip it.
- **Mouse in the same tap: no new permission, per the docs.**
  - `CGEvent.tapCreate` says event taps "receive key up and key down events if one of the following
    conditions is true": the process runs as root, or "access for assistive devices is enabled". Mouse events
    aren't named as gated.
    https://developer.apple.com/documentation/coregraphics/cgevent/tapcreate(tap:place:options:eventsofinterest:callback:userinfo:)
  - `CGPreflightListenEventAccess()` has no discussion text on its page.
    https://developer.apple.com/documentation/coregraphics/cgpreflightlisteneventaccess()
  - The tap already holds the listen access the key-down mask needs, so adding `leftMouseDown` and
    `rightMouseDown` to the same mask asks for nothing new.
  - Batch B confirms no new TCC prompt on the first Live run after this change. If one appears, the mask goes
    back to keyboard only and the disclosure drops "or mouse".
- **Residual.** Under Secure Event Input the tap sees no keys (TN2150), so a takeover typed into a password field
  goes unseen. The restore step refuses to activate under Secure Event Input anyway (`secure_input`).

## Security review delta (2026-12-18)
- **L5a, a stop restores home (the human's R1 decision: home comes back on ANY stop).** The stop gesture's own
  keys and click are not a takeover: user input that came no earlier than `HoldSlot.stopGraceNs` (3 s) before a
  stop is the gesture itself, so a stop's release (Esc Esc, the Stop button, a brain stop, disarm, peer loss,
  signal exit) still restores home under the restore step's own conditions (target positively in front, home the
  same live app, Secure Event Input off, the 650 ms cap). Earlier input, or a frontmost read naming another app,
  is a takeover and is left alone. A `bring_back` at the task's end still treats any input during the hold as a
  takeover, and acts are refused `focus_changed` after any input.
- **L2:** the tap fires the stop before it calls the takeover hook.
- **L5b, confirm cards after a bring-forward.** Before a card is shown the hold ends (`bring_back`: home comes
  back), so the user answers in their own app and nothing they type is a takeover. After `y` a fresh gated
  bring-forward (its own focus decision, ticket and disclosure; at most 2 per task; never a second card: a
  toggle-on decision there is refused) puts the app back in front, then the confirmed act re-checks as usual.
  Anything else prints one clear line and nothing is done. After `n` home is already back.
- **L1:** the overlay notice escapes the app name. **L4:** the disclosure says touching the keyboard or mouse
  "ends the task after the current step".
- **L3 (residual, batch B B6):** the source-pid test that keeps our own posted events from counting as a takeover
  is advisory: Apple doesn't document `eventSourceUnixProcessID` for `postToPid` events. If it fails, the effect
  is a false takeover (the task ends early: the safe side).

## Amendment 2026-12-18 (fix-f053-activation C0)
- **Counting.** `focus_change` (and the per-app counter) now follow the amended wire rule (ADR 0024, 2026-12-18):
  true only when the target was seen in front or a restore activation ran. Before, any accepted activate call
  counted, so an activation macOS dropped counted as a focus change.
- **Wording.** A `failed` bring-forward with no reason prints "macOS didn't bring <App> forward; click <App> once,
  then run again" (it was "(unknown)").
