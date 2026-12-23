# Vision-first computer use: design note

Status: **draft, 2026-12-23**. Implements ADR 0073 and launch.md § V, step (4). Safety rows come from
docs/policy.md. This note covers how the pieces fit. The policy table, the live harness and the gate rebuild have
their own documents.

## 0. What the Claude docs say (read 2026-12-23)

Source: https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool (plus the pages it links).
Quotes are exact.

- **Tool:** `{"type": "computer_toolset_20260801"}`. It is a client toolset and "The request needs no beta header".
  Claude calls the 17 member tools as `tool_use` blocks with `"toolset_name": "computer"`. Each `tool_result` must
  echo `toolset_name`, and only `text` and `image` content is allowed in a result.
- **Models** (supportedModels): `claude-fable-5-2`, `claude-mythos-5-2`, `claude-fable-5-1`, `claude-mythos-5-1`,
  `claude-fable-5`, `claude-mythos-5`, `claude-opus-5-6`, `claude-opus-5-5`, `claude-opus-5`, **`claude-sonnet-5-6`**,
  `claude-sonnet-5-5`, `claude-sonnet-5`, `claude-haiku-5-5`, `claude-haiku-4-5-20251001`, `claude-opus-4-8`,
  `claude-opus-4-7`, `claude-opus-4-6`, `claude-sonnet-4-6`, `claude-opus-4-5-20251101`. Claude Opus 4.7, Opus 4.6,
  Sonnet 4.6 and Opus 4.5 work only through the older `computer_20251124` (beta header `computer-use-2025-11-24`).
  Opus 5.5 on the Claude API accepts only the toolset.
- **Members:** `screenshot`, `zoom` (`region: [x0,y0,x1,y1]`), `left_click`, `right_click`, `middle_click`,
  `double_click`, `triple_click` (optional `coordinate`, plus optional `text` naming modifiers: `shift` / `ctrl` /
  `alt` / `super` or a `+` join), `left_click_drag` (`start_coordinate`, `coordinate`), `mouse_move`,
  `left_mouse_down`, `left_mouse_up`, `cursor_position`, `scroll` (`scroll_direction` up/down/left/right,
  `scroll_amount`, optional `coordinate` and `text`), `type` (`text`), `key` (`text`, `repeat` 1–100),
  `hold_key` (`text`, `duration` up to 300 s), `wait` (`duration` up to 300 s).
- **Entry params:** `type`, `configs` (per member: `enabled`, `defer_loading`), `cache_control`, and
  `allowed_callers: ["direct"]`. The API **rejects** `name`, `display_width_px`, `display_height_px`,
  `display_number` and `enable_zoom`. All members are on by default, zoom included.
- **Batches:** a response can hold several blocks. Run them **in order** and stop at the first failure. Answer each
  later block with `is_error: true` and exactly `Not executed: an earlier computer action in this turn failed.`
  Every block needs a result. "If your application asks a human to confirm consequential actions, make that check
  before each block runs". If a batch doesn't end with `screenshot`, we may attach one to its last result.
- **Image limits:** the API never downscales a `tool_result` image; an oversized one is a validation error. Every
  toolset model is on the high-resolution tier: at most **2,576 px on the long edge** and **4,784 visual tokens**
  (`⌈w/28⌉ × ⌈h/28⌉`, about 3.75 MP). A request with more than 20 images has a stricter limit per image: neither edge
  may pass 3,000 px. Each screenshot costs about 1,000–1,800 input tokens. The toolset itself adds about 4,520 input
  tokens; turning zoom off saves about 410.
- **Coordinates:** "Every `coordinate`, `start_coordinate`, and `region` value, and the position that
  `cursor_position` reports, is in the pixel space of the full-display screenshots you return". This holds after a
  zoom too. "macOS Retina displays capture screenshots at a device pixel ratio of 2". The SDK guide adds two rules:
  keep the screenshot size fixed for the session with the display's aspect ratio, and refuse a point outside the
  screenshot rather than clamp it. Recommended capture sizes: 1280x800 or 1366x768 for web, nothing above 1920x1080.
- **Caching and history:** put one breakpoint after system + tools, and up to three on the last `tool_result` of
  the latest turns, moved forward every turn (four at most). Sonnet 5.6 has **preserved thinking** (adaptive, always
  on, default effort `medium`). Pruning screenshots invalidates later thinking, so use on-demand compaction (beta
  `compact-2026-09-04`), or prune several at once with `thinking-binding-controls-2026-08-01` +
  `prefix_mismatch_behavior: "drop_block"`. Minimum cacheable prefix: 512 tokens. Cache reads on Sonnet 5.6 cost
  $0.10/MTok (base $2/$10). Pre-warm: `max_tokens: 0` with an explicit breakpoint.
- **Security:** classifiers scan screenshots for prompt injection by default. "Ask a human to confirm decisions
  that might result in meaningful real-world consequences". Get user consent before enabling the tool.
- **Prompting:** put the instruction text before the screenshot, which "improves click accuracy". Ask Claude to
  zoom on small text. Prefer keyboard shortcuts for dropdowns and scrollbars.

**Default model:** `claude-sonnet-5-6` ("Fast" latency; $2/$10). Escalate to `claude-opus-5-6` when the live suite
shows that a level needs it.

## 1. The loop (brain)

`hc.cu.loop` replaces the line grammar's turn when the flag `acting = "vision"` is set (§ 9). One task runs this:

1. Build the request (`hc.cu.request`). `tools` holds the toolset entry with `cache_control`, then our extra tools
   (§ 4, `strict: true`, sorted by name so the prefix stays byte-stable). `system` is one fixed prompt with no
   persona. The first user message has the task text, then the AX context block, then the screenshot.
2. Stream the response and check `stop_reason` (`refusal` ends the task; `max_tokens` re-asks once). Then run the
   blocks in order. For each block: parse it into a typed `CuAction` (`hc.cu.actions`; bounds checks: the point is
   inside the shot, `repeat` ≤ 20, `scroll_amount` ≤ 15, `wait` ≤ 10 s, `hold_key` ≤ 2 s; anything else is
   `is_error`) → hit-test (§ 2) → **gate** (§ 3) → ticket → client `input` → result. The first failure halts the
   batch with the docs' halt text.
3. Every result gets fresh AX context as a `text` block. The last result of a batch also gets a settled
   screenshot (§ 6), unless the batch already ended with `screenshot`, and only when the frame changed.
4. Stop, the step cap (`RunSettings.max_steps`, counted per input action), the budget, `done` (an end turn with
   no tool calls) and the user's takeover (§ 5) all end or pause the loop exactly as `run_loop` does now. A stop
   always wins.

The model never sees an element ref. Coordinates are the only targets. Every value from the screen goes into
the prompt fenced as data (`hc.observe.fence`).

## 2. AX as a helper (client)

- **Context per screenshot** (`AXContext`, ≤ 600 chars): the front app's name and bundle id, the window title, the
  URL host and path (browsers), the focused element's role, label and secure flag, and up to 25 visible labelled
  controls (`role "label" @ x,y` in shot pixels). It comes from the existing walker with a 60 ms budget. It is a
  hint for the model. The gate never trusts it as the source of facts.
- **Hit-test at every point:** `AXUIElementCopyElementAtPosition` at the mapped screen point. It returns role,
  subrole, label (≤ 80 chars), `secure`, `in_web`, `in_search`, `container`, window kind and owner (bundle id and
  pid), plus a fingerprint, reusing HCAccess's fingerprint. The fingerprint and labels feed the gate (§ 3), the
  step label ("Clicking "Search"") and the steps log. The client hit-tests again right before posting. If the
  fingerprint differs from the one in the ticket, the act is refused as `stale`, and the model gets
  `Error: the element under this point changed; take a screenshot` (closes the gap between check and use).
- **AX as an accelerator only:** we keep AX `set` for native single-line text fields and AXPress for menu items,
  where they read back cleanly. Every AX failure falls back to pixels. Background jobs that don't need the screen
  keep the AX path.

## 3. The hit-test gate

Every `CuAction` becomes an `Action` for the existing `Gate.decide`. The stages are rebuilt from docs/policy.md
as one table (`brain/hc/safety/rules/policy.toml` + `hc.safety.policy`), tested as a matrix of action × facts.
The facts are: the member (or extra), the hit facts at the point (for clicks, drags and scrolls), the focused
element (for type, key and paste), the front app and its bundle id, the URL host, the text (for type and paste),
and the decisions model's checks.

- **Allow:** clicks, scrolls, drags, moves, typing and paste outside secure fields, shortcuts, launch, open_url,
  spotlight, Spaces, zoom and screenshot.
- **Ask (one card):** a click, or a Return / ⌘↩, that sends or spends. ADR 0072's structure-first check plus the
  model decides this. Quitting an app with unsaved work also asks.
- **Deny:** a secure hit or focus, the deny-listed apps (hard_deny.toml: System Settings, Passwords, Keychain,
  password managers, permission prompts, handcuffs itself), look-alike names, CAPTCHAs and the payment step.
- `wait`, `cursor_position`, `screenshot` and `zoom` post nothing. They still go through the gate as read-only
  actions, so the "every action path" rule holds.
- **Stale-click guard:** a coordinate action whose 64×64 px patch around the point has changed since the last
  screenshot the model saw (FrameDiff on the client's last frame) is answered `is_error`: "the screen changed
  here since your last screenshot". The rest of the batch halts.

## 4. Our extra actions (custom tools, `strict: true`)

| Tool | Input | Client does |
|---|---|---|
| `paste` | `text` (≤ 4,000) | Save every pasteboard item and type, then `setString`, then ⌘V to the front pid (via HeldLedger), then wait ≤ 300 ms. Restore only if `changeCount` is still ours. The default for multi-character text in browsers, Electron apps and rich editors; `type` covers the rest. Never into a secure field. |
| `launch` | `app` (name or bundle id) | The existing `launch` (trusted location, LaunchTrust, catalog resolve), then activate. |
| `spotlight` | `query` | ⌘Space at HID level, wait for the Spotlight window, then type the query. Return is the model's next `key`. |
| `open_url` | `url` (https/http only), optional `app` | `NSWorkspace.open(_:withApplicationAt:)`. Other schemes, `file:` and `javascript:` are refused. |
| `space_left` / `space_right` | none | ⌃← / ⌃→ at HID level (only these two combos go to the HID tap), then wait for the Space to settle. |

## 5. Screen ownership

- **Yield instantly.** The client's listen-only tap (StopTap's tap, extended to mouse moves and clicks) sees input
  that doesn't carry our event-source marker (`eventSourceUserData`, set on every event we post). That input is
  the user's. The client then refuses new posts (`busy/user_active`), releases anything held (HeldLedger), and
  sends the existing `user_activity`. The brain pauses the loop, and the step panel shows "Paused: you're using
  the Mac".
- **Resume when idle.** After 2 s with no user input (open question 3), the brain resumes with a fresh screenshot.
  If the front app changed during the pause, it resumes only if the task's own app is still running.
- **Typing pause.** Before any action that moves keyboard focus to another app (launch, open_url, spotlight,
  Spaces, ⌘Tab, or a click whose hit window owner isn't the front app), the client waits until there has been
  **no key-down for 0.5 s**, at most 5 s, else `busy`. Keys the user is typing elsewhere never land in the newly
  opened app.

## 6. Capture hygiene

- **Full-display capture** (`DisplayCapture`, new beside F074's window capture): `SCScreenshotManager.captureImage`
  with `SCContentFilter(display:excludingApplications:exceptingWindows:)`. The excluded apps are handcuffs (every
  `dev.handcuffs*` process: the overlay, step panel and cards), password managers (the Passwords app, Keychain
  Access, and a list in `capture_exclude.toml`: 1Password, Bitwarden, Dashlane, LastPass, KeePassXC, Proton Pass),
  and every hard-deny bundle. A deny-listed app in front means **no capture at all**: the step ends with the
  deny card.
- **Private mode** (F042): `SCContentFilter(display:including:[the private app])`. Nothing else is ever in the
  frame. Browser private windows (Safari Private, Chrome Incognito) are excluded by window when the client can
  identify them (open question 2). Until then, a task in a private browser window asks once before the first
  capture.
- **Frames only on change.** After an input action, the client polls every 50 ms until two frames in a row differ
  by less than the FrameDiff threshold (settle), for at most 1.5 s, and sends one frame. An unchanged frame isn't
  attached again. The model gets `Screen unchanged.` as text instead.
- Frames live in memory only. Nothing is written to disk except in the live harness's run records, which exist
  only inside the VM.

## 7. Coordinate mapping (client `ScreenMap`, pure, unit-tested)

- One **active display** per task: the display holding the target window at the start (else the main display).
  The shot size is fixed for the task: `fit(points.w, points.h)`, long edge ≤ 1,280 px (§ 8), aspect preserved.
  For 1512×982 pt that gives 1280×831 (46×30 = 1,380 tokens, under every limit). We capture at the display's
  backing scale and downscale, so Retina is handled by mapping from **points**, never device pixels.
- Shot → screen: `X = frame.minX + (x + 0.5) · frame.width / W`, and `Y = frame.minY + (y + 0.5) · frame.height / H`,
  in the global top-left space that CGEvent and AX share. Screen → shot (for `cursor_position`) is the inverse,
  floored. A point outside `[0,W)×[0,H)` is refused, never clamped. A zoom `region` maps the same way, and its
  image is fitted to the same W×H bound.
- Each `screen_result` has a `shot_id`. Every `input` names the shot its coordinates came from, and the client
  maps with that shot's frame. If the active display is gone or changed (resolution, arrangement, the window moved
  to another display), the act is refused `stale` and the brain re-takes a screenshot. A display move becomes a
  context line ("Now on display 2"); the shot size stays fixed (letterboxed if the aspect ratio differs).
- **Tests:** a table of displays (1x, 2x, 3x scale; negative-origin secondaries to the left of and above the main
  display; portrait; 5K at 2x; sizes that are odd after fitting) × points (corners, centre, last pixel) checks
  round trips and inside-the-target-rect cases. FixtureKit draws a grid app with known button rects. A
  `hc-cu-check` tool (manual, like hc-capture-check) clicks each target through the real map and reads the hit-test.
  The live suite's level 1 includes a "click the 4px target" scenario on every display layout the VM allows.

## 8. Speed

- **Plan on the partial transcript.** When a partial arrives (transcript `is_final: false`), the brain starts the
  screenshot and AX context and sends the `max_tokens: 0` cache pre-warm with the same thinking and effort. The
  real request goes out on the final transcript. Only the task text differs.
- **Caching:** the order is toolset → extras → system (all frozen). Breakpoints go on the toolset, on system, and
  on the last two batch results. We verify `cache_read_input_tokens` > 0 in the steps log on every turn after the
  first.
- **Several actions per turn:** the system prompt asks for a batch of sure steps, ending with `screenshot`. The
  client runs a batch without a brain round trip between blocks, except for the gate and hit-test (local, < 20 ms).
- **Smaller screenshots:** long edge 1,280 px JPEG (FrameEncoder ladder, ≤ 250 KB). Zoom covers fine print. We
  try 1,024 if the suite shows no accuracy loss.
- **Effort:** start at `low`, then sweep low/medium on levels 1–2. Thinking display stays `omitted`, except
  `summarized` in the harness for diagnosis.
- **YouTube timing benchmark** (harness scenario `L2-youtube-play`): "open YouTube in Chrome, search lo-fi music,
  play the first result". Measured from the typed task's submit to the first frame where the video is playing
  (the harness checks the page with AX), plus time per step and model ms vs action ms. Target p50 ≤ 20 s and p95
  ≤ 35 s, against the line-grammar baseline from step (5). It's a row in `make bench-live`.

## 9. Provider interface

`hc.providers.computer_use.CuProvider` (Protocol): `async step(history, frame, context) -> CuTurn`, where
`CuTurn` = a list of typed `CuAction` + text + usage + stop reason. History is provider-owned and opaque to the
loop. The first adapter is `anthropic_cu.py` (the toolset, extras as custom tools, caching, compaction). OpenAI's and Google's computer-use models and a local model come later. Each will be an adapter that maps its own
action names onto `CuAction`, with identifiers taken from their docs when we build it. The gate, client and coordinates never change per provider. Routing: `[planner] provider =
"anthropic"`, `model = "claude-sonnet-5-6"`, `acting = "vision"`. The README says v1 is Anthropic-first.

## 10. UI (existing pieces)

- The **step panel** (StepFeed / StepText, Graphite) gets one line per action from fixed templates plus the
  hit-test label: "Clicking "Search"…", "Typing in "Search YouTube"…", "Opening Chrome…".
- The **cursor glide** (F069 AgentCursorView) goes to the mapped point while the gate decides. The click posts
  when the glide lands. A new `label` field on `overlay` (≤ 40 chars, rendered beside the tile) shows
  "Atlas · Clicking". It is never a screen label, so injected page text can't be rendered at the cursor.

## 11. Behind the flag, and when it goes

`acting = "ax"` keeps today's path whole: line grammar (`hc.lang`), element-table-only planning
(`hc.prompts.planner`), ClickLadder rungs 1–4, `tap_fallback`, the tap half of `input_front`, and step_check's
fingerprint re-plans. **Deleted** once the vision path has: (a) a 10× sign-off on levels 1–2 at ≥ the AX path's
pass rate, (b) level 3 signed off, and (c) one week of 3× smokes with no regression the AX path wouldn't have
had. Deletion is one PR with a progress entry. AX `set` and press stay as accelerators.

## 12. Module map

| | Brain (`brain/hc/`) | Client (`app/Sources/`) |
|---|---|---|
| New | `cu/loop.py`, `cu/actions.py` (members + extras, bounds), `cu/request.py` (prompt, caching, history/compaction), `cu/extras.py` (tool schemas), `providers/computer_use.py`, `providers/anthropic_cu.py`, `safety/policy.py` + `rules/policy.toml`, `session/screen_owner.py` | `HCCapture/DisplayCapture.swift`, `HCCapture/ScreenMap.swift`, `HCClient/CuExecutor.swift`, `HCClient/HitTest.swift`, `HCClient/AXContext.swift`, `HCClient/Paste.swift`, `HCClient/ScreenOwner.swift` (marker, yield, typing pause), `hc-cu-check` |
| Changed | `session/run_loop.py` (flag dispatch), `session/session.py` (submit `CuAction`), `safety/stages.py` (policy stage replaces one-offs), `providers/routing_config.py` (`acting`), `telemetry/steps_log.py` (member, hit role, ms, cache tokens, shot hash), `wire/` (v1.15) | `HCInput/RealEventSink.swift` (marker; HID tap for ⌘Space and ⌃←/→ only), `PointerClick.swift` (general click/drag/scroll), `TextType.swift` (no AX target needed), `HCOverlay` (label), `HCAppCore/StepText.swift` |

## 13. Protocol sketch (minor 15; closed bodies, integers only, no floats)

- `screen` B→C `{reply_to?, purpose: "turn"|"settle"|"zoom", region: [x0,y0,x1,y1]|null}` →
  `screen_result` C→B `{shot_id, display_id, width, height, unchanged: bool, image: {media_type, data}|null,
  context: {app, bundle_id, window_title, url, focused, controls[≤25]}, refusal: null|"private_mode"|"denied_app"|
  "no_permission"}`.
- `hit_test` B→C `{shot_id, point}` → `hit_result` `{shot_id, role, subrole, label, secure, in_web, in_search,
  container, window_owner: {bundle_id, pid}, fingerprint, stale: bool}`.
- `input` B→C `{decision_id, ticket, shot_id, member: "left_click"|…|"paste"|"open_url"|…, args, fingerprint|null}`
  → `input_result` `{status: verified|failed|unverifiable|refused, reason, via: "pointer"|"ax_set"|"ax_press"|
  "keys"|"paste"|"workspace", ms}`.
- `user_activity` (exists) gains `phase: "yield"|"idle"`. `overlay` gains `label`.
- Size: one line is at most 4 MiB, so a 1280 px JPEG (≤ 250 KB base64) fits easily.

## 14. Open questions

1. Which display when the task's app spans two? (Proposed: the window's display, fixed per task.)
2. How the client identifies Incognito / Private windows. AX window titles aren't reliable. Options: Safari's
   `AXIsPrivate`-like attributes (to probe), Chrome's window-title suffix, or treating any private window as
   non-capturable.
3. The idle time before resuming (2 s?) and whether a resume needs "Atlas, continue".
4. Effort `low` vs `medium` on Sonnet 5.6, and when to escalate to Opus 5.6.
5. Compaction (beta) vs short tasks with no pruning: is a 40-step cap enough to stay under 20 images? If not, we
   compact at 18.
6. Should `paste` show a heads-up when the user's clipboard held a file or image (restore loses promises)?
7. How the payment step is detected for pixels: card-number fields (`autocomplete=cc-*` isn't in AX), so the
   policy uses label + money + model. That needs a matrix row set.
8. Cost: about $0.2–0.4 per 20-step task by estimate. A 10× level sign-off of about 8 scenarios is close to the
   $25 cap, so the harness must report spend per run.
