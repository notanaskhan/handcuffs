# 0076 — Vision phase 2: direct routes, instant yield, context, early planning

Status: accepted for the slice (builder, 2026-12-23; merged without deep review per the human). Builds on ADR 0075
(vision-core) behind `acting = "vision"`; design note docs/design/vision-first.md §§ 4, 5, 8, 10; policy rows from
docs/policy.md (unchanged by this ADR).

## Decisions

1. **Direct routes are custom tools** beside `computer_toolset_20260801` (the docs, read 2026-12-23, allow custom
   tools in the same `tools` array; a custom tool's `tool_use` has no `toolset_name`). `hc.providers.cu_tools`
   holds the fixed, `strict` definitions (sorted by name, so the cached prefix stays byte-stable);
   `hc.cu.extras` parses and bounds them. The system prompt says "direct routes first" (URLs such as
   `youtube.com/results?search_query=…`, `launch`, Spotlight, Spaces, `paste` for long text).
   - `open_url {url, app?}`: http/https only, a host, no user info, no loopback / private / link-local /
     `.local` host. Gated as a `launch` of the browser (`app`, else the front app when it is a browser, else the
     model must name one), with the `url` in the Action's args so the decision binds it. The ticket's body
     carries the bundle id hard-deny resolved; `hc.safety.cu_body` mints one only for a known browser. The client
     opens it with exactly that app (NSWorkspace) and only if the app handles the URL. Chosen over ⌘L + paste +
     Return: no clipboard, no focus dependence, no Return to judge.
   - `spotlight {query}`: gated as `keys cmd+space` against the focus (the table's `spotlight` column) with the
     query bound; the client posts ⌘Space at the HID tap and pastes the query into Spotlight. Return is the model's
     next, separately gated `key`.
   - `space_left` / `space_right`: `keys ctrl+left|right` (switch_app); ⌃←/⌃→ at the HID tap. The HID tap takes
     exactly these three chords (an allow-list in the sink).
   - `paste {text}`: a `put` into the focus, like `type`, never into a secure field.
2. **Instant yield (no new message).** The client marks every event it posts (`eventSourceUserData` = `0x6863_6375_6666_7331`), extends the
   listen-only stop tap to mouse moves, drags, scrolls and other-button downs, and treats any unmarked input
   (not our pid) as the user's. While Live it sends the existing `user_activity` at most every 250 ms, refuses
   any `input` with `user_active` when the user's input is under 250 ms old, aborts a step part way (held keys
   and buttons released through the HeldLedger), and before a focus-moving member (launch, open_url, spotlight,
   Spaces, a click on an app that isn't in front; ⌘Tab stays refused as a system combo) waits for a 0.5 s typing pause (≤ 5 s, else `busy`; human decision
   (a)). The brain notes `user_activity` (`CuReplies.user_at`), stops posting the rest of the batch, emits a
   `yield` record (app channel 1.11 progress kind `paused`: "Paused — you're using the Mac") and an overlay label,
   and resumes after 1.5 s with no `user_activity` from a fresh screenshot (`hc.cu.yield_wait`). A stop ends the
   wait; a pause over 120 s ends the task as paused. Design note § 5 sketched a `phase` on `user_activity`; it
   isn't needed: the brain measures idle from the messages' absence.
3. **Context with each screenshot.** The client fills `screen_result.context`: window title, the URL (browsers:
   host and path only), the focused element and up to 25 visible labelled controls at their shot points. The
   brain fences it as screen data and caps it at 1,500 characters before fencing (extra controls are counted,
   not listed). It is a hint for the model; the gate never reads it.
4. **Plan on the early transcript.** At the speech pause the app tree (`hc.session.early_plan`) starts the first
   screenshot and model call on the latest partial (`hc.cu.prewarm`); the task claims it when its final text
   matches (case, spacing and trailing punctuation aside), else it is cancelled and the turn starts fresh.
   Nothing is posted early; every action still goes hit-test → gate → ticket → client. The early opening has its
   own fence tag, and the task refuses typed text or URLs carrying it. `cu_end` gains `prewarm_ms` (the head
   start); `first_action_ms` stays measured from the task's start.
5. **Overlay label.** "Atlas · Clicking" (fixed templates by member, `hc.cu.labels`, ≤ 40 characters) rides the
   existing `overlay.notice`; the client strips control and format characters, caps it at 40 and draws it as a
   capsule in the agent colour beside the cursor tile. Never a screen label or model text.
6. **Return facts on the vision path (ADR 0072).** `hit_result.facts` gains `container`, `in_search`,
   `in_toolbar`, `autocomplete` and `default_button` from the client's ancestor walk; `CuView` passes them to
   the gate, and `CuView.grant_view()` is False only when the touched element's container is exactly `none`.
   A Return in YouTube's autocompleting search box therefore just runs (the table's `search_field` row); every
   missing or unknown fact still reads as a send.
7. **MEDIUM backlog from ADR 0075.** M1: the focus fingerprint is re-read right before type/key/paste (`stale`).
   M2: our pasteboard write carries the nspasteboard.org transient and concealed markers; the user's items are
   restored only after the paste settled and only if the change count is still ours. M3: a private browsing
   window in front (Safari Private, Chrome Incognito, Firefox Private, Edge InPrivate; a heuristic over the
   window title and toolbar outside any web area, to verify on the VM) is never captured, hit-tested or acted on
   (`private_window`); the task ends saying so. M6: click / scroll modifiers and a key's repeat count are Action
   args (the decision's digest binds them; `cu_body` refuses a body that differs), and `repeat` > 1 only for
   arrow, Tab, Page, Home/End, Delete and Escape keys (with at most shift). M7: a task cancel's release and
   acknowledgement are queued behind the computer-use queue (then the act queue), and every effect re-checks the
   task fence, so an input in flight finishes or is refused before the cancel is acknowledged.
8. **Protocol v1.16** (lockstep): the five new `input` members, the five Return facts, `private_window`. App
   channel 1.11: progress kind `paused`.

## Not done here

- Security pass (one, 2026-12-23): CLEAR, no HIGH. Fixed anyway (tightening only): M1, `open_url` refuses every
  non-global address in any browser form (IPv4 shorthand, decimal, hex, octal per `socket.inet_aton`; IPv6 via
  `is_global`), single-label hosts and local suffixes (a public name resolving to a private address is a known
  gap); M2, the runner reads every string a step carries (text, URL, Spotlight query) for the session's and an
  early opening's fence tags and the marker word, folded like the fence-text stage. Backlog: credential and card
  checks on a URL or query; a click on a Spotlight result can open what `launch` denies (treat presses in a
  launcher as open_app/ask); drop the prewarm slot on stop, cancel, task end and after ~10 s; private-window
  detection fails open (unreadable window, English suffixes, a visible non-front private window still captured);
  accept the event marker only with our own pid or a per-launch value.
- The human's four policy decisions relayed on 2026-12-23 (grant words keep ask; clicks with no AX element
  allow; Return on an ordinary button or link allows; closing with unsaved work asks) are **not implemented in
  this branch**: changing the gate's deny/ask cells was not done from a relayed message. `docs/policy.md` keeps
  them under "Open for the human". Consequences today: a click or a Spaces switch with nothing readable at the
  point or focus is refused (with an honest "nothing readable" text, not "secure field"), and a Return in
  Spotlight asks (Spotlight is a launcher, so its Return is a send).
- Compaction, streaming, the drag end-point gate, the zoom-region stale guard: still phase 3.
- Every live check (the VM): private-window detection, the HID chords, the yield on real input, the YouTube
  timing benchmark with and without the early plan.
