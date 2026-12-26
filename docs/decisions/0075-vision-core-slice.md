# 0075 — Vision-core: the first computer-use slice behind `acting = "vision"`

Status: accepted for the slice (builder, 2026-12-23; merged without deep review per the human). Implements part
of ADR 0073 and docs/design/vision-first.md. The policy table is ADR 0074's.

## Decisions

1. **Routing flag.** `[planner] acting = "vision"` (anthropic only; `cu_model` optional, default
   `claude-sonnet-5-6`) runs `hc.cu.loop` instead of the line grammar. Default stays `"ax"`. Private mode always
   keeps the AX path (the client refuses every `screen` in Private mode).
2. **Protocol v1.15.** `screen` / `screen_result`, `hit_test` / `hit_result` (read-only, no ticket) and `input` /
   `input_result` (ticketed). Closed bodies, integers only (protocol/CHANGELOG.md).
3. **One gate, one ticket per step.** A computer-use step becomes an ordinary `Action` by effect (tap, put, keys,
   scroll, launch; reads are `look`) whose args carry the member and its shot point, so the decision's digest
   binds them. Its resolver is a `CuView` (hit facts as `e1`, the focus, `policy_facts()` with the member). It goes
   through `Session.submit(action, cu=view)` (the one choke point) and the session's own `Gate`; the context is set
   at one registered store site (`hc.session.cu_submit.prepare`). Safety derives the `input` body
   (`hc.safety.cu_body`) only when the step agrees with the Action; a computer-use decision mints only `input`,
   an element-table decision never does. The card's Yes is ticketed with the held step's own context.
4. **No element fails closed.** A point or focus where AX reads nothing has no element (the policy's
   `no_element` row: deny), not an invented "unknown" control.
5. **Client.** Full-display capture (`SCContentFilter(display:excludingApplications:)`; handcuffs, this process,
   password managers and the hard-deny system apps excluded, and no capture at all when one is in front),
   `ScreenMap` (points, refuse never clamp), the stale-click guard (window owner and element fingerprint re-read
   right before posting), every down through `HeldLedger`, pointer motion through `HeldLedger.motion` (a second,
   motion-only HID-tap post in the real sink), paste with pasteboard save/restore. A launch waits for the front
   app to stay put for 300 ms (≤ 2 s); a late activation that still flips the front app is refused `stale` and
   the loop re-plans from a fresh look.
6. **Cost defaults.** Long edge 1,024 px JPEG (≤ 250 KB), prompt caching (toolset + extras, system, the two latest
   user turns), the last two screenshots kept (older ones become a text placeholder; pruning sends
   `thinking-binding-controls-2026-08-01` with `prefix_mismatch_behavior: "drop_block"` as the docs require),
   effort `low`, an unchanged frame is never resent (`Screen unchanged.`), batches encouraged. Spend per task goes
   to the steps log (`cu_end`, micro-dollars) and one cost line.

## Guardrail changes (each documented in the test that holds it)

- F179 barrier order: the `if cu is not None:` branch of `Session.submit` / `submit_confirmed` is exempt (each
  computer-use step is judged on its own fresh hit-test; the AX step check doesn't apply).
- F048 registry: path `vision`, its callers, Action sources, agent sites, the `io.send` handed to `CuClient`
  (sends only `screen` / `hit_test`), the `_input_from_ticket` validate site, the `cu_submit` store site.
- Capture: HCClient may depend on HCCapture; the display filter may only exclude apps (`excludingWindows:` banned).
- Input: the real sink holds exactly two HID-tap posts (button, motion).

## Deferred (phase 2)

`open_url`, `spotlight`, `space_left/right` extras; the event-source marker and instant yield on mouse moves
(today: never post while a key or button is held, refuse `user_active`); compaction; the drag's end-point gate;
AX `controls` and window title / URL in the context block; zoom-region stale guard (FrameDiff patch); pre-warm on
the partial transcript; streaming the model reply.

**Amendment (2026-12-26, engine R3 item 4).** Decision 1's default changed: an `anthropic` planner with no
`acting` line now runs the engine (`"vision"`); `acting = "ax"` keeps the line grammar. Other providers and
Private mode still run only the AX path (docs/engine/notes.md, R3 item 4).
