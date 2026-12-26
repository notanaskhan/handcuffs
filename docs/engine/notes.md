# Control engine: decisions and measurements

- 2026-12-25, measured on this Mac (Chrome, separate profile, self-made page + Wikipedia, DuckDuckGo HTML,
  Hacker News): waking the page (role read on the app, then poll for a non-empty AXWebArea) 104–292 ms cold,
  40 ms warm; once not ready after 3 s (keep the three outcomes separate). `AXUIElementsForSearchPredicate`
  pass A (buttons, links, controls, text fields, visible only) 0–5 ms for 27–123 results; pass B (any type +
  text) < 6 ms; pass C (any visible + action reads) 4–144 ms. Well under the 20 ms target: the live map is viable.
- In Chrome's basic mode a `<div onclick>` "Select" box appears only as AXStaticText and no plain group lists
  AXPress; with AXEnhancedUserInterface on (the app already leases it while working, ADR 0082) such a div is
  an AXGroup listing AXPress. Pass C therefore runs with the enhanced flag on; vision stays the fallback.
- The design file `realtime-control-engine.md` and `page-control-test.zip` were not provided yet; the plan's
  section 10 is the working spec.
- 2026-12-25, Release 1 engine core (branch engine-core). Map refresh uses the no-capture fallback (pass A every
  200 ms while a task works on the app, fingerprint compare); SCStream is left for later (no recording
  indicator). The fingerprint leaves out the focus flag: any click focuses its target, which is not a page
  change (else a dead button never reads as `noEffect`).
- A map action is the ticketed `input` member `map_act` (protocol v1.25), not a new message type: it reuses the
  ticket, arm, expiry, replay, fence, Private-mode, own-app and user-input checks of `input`. It names an
  element (version + id + the judged role/label/sensitive), never a shot point; the client re-finds the element
  by role and label when the version moved and refuses `stale` unless exactly one matches.
- Return after `type_into` runs as the vision `key` step on the real focus facts (search structure, container),
  because map elements carry no ancestry yet; a map `key` on a web field with unknown container is a send.
- Live smoke on this Mac (tools/engine_smoke.sh, self-made page in a separate Chrome): map 18 ms cold / 7 ms warm
  (13 elements, pass A+C with the enhanced flag), click 205-220 ms end to end = find 7-12 ms (a fresh pass A),
  check 51-60 ms (two point checks 50 ms apart), act 37-47 ms (move, 15 ms, down, 15 ms, up), verify ~107 ms to
  `confirmed` (first poll at 100 ms); `noEffect` at ~870 ms. Chrome's checkbox value reached AX only after
  ~800 ms (verify 884 ms). 10/10 steps judged right incl. a re-rendering button and a pass C clickable div.
- Security review fixes (2026-12-25): right before the first event of every map action the live element's role,
  secure flag and label (computed exactly as the map computes it, cleaned and capped like the wire form) must
  equal the judged ones. A gone target is found again only in place (same role and label, frame edges within
  4 pt, same neighbours in map order); at the click point an identical re-rendered copy in the same place is
  accepted (a 700 ms re-rendering button: 4/5 confirmed, 1 uncertain, never another control). Not done: the
  client doesn't know which actions the gate judged effectful, so the in-place re-find applies to all (adding
  that to `args.map` is a protocol change; the brain already never retries an unconfirmed effectful step).
  Elements now carry `near` (nearest named ancestor, as the vision path): the map build reads one parent per
  element (+2-5 ms on the test page).
- 2026-12-25, Release 1 lists and reflexes (branch engine-lists, protocol v1.26). `map` with `lists: true` adds
  each element's ancestor `group`, the ancestors (up to 8 levels: role, subrole, frame; no label) and the
  visible static texts; Lists, the Resolver and the fast-model pick run in the brain (`hc.engine`, pure). Chrome
  drops plain wrapper divs (a card's box often isn't in the tree), so a one-column list takes the texts beside
  its items by row band; without that, item text would be the price box only.
- The reflex (`hc.cu.reflex`) is the first route of every Live computer-use task: only a whole simple command
  parses ("open" / "play" never press by name: those are app or media requests); no map or no clear target
  hands over to the planner at once; `noEffect` or `uncertain` after the press hands over too (an uncertain
  send / purchase / delete stops). Cost of a miss: one map request (20-60 ms) before the planner's look.
- Consent banners: a region whose own texts carry a consent word (hints.toml `[consent]`) with reject / close /
  accept buttons. The reflex answers it only when it blocks the target (overlap or a modal dialog), choosing
  reject or necessary-only, else close, and accept only when nothing else is offered. Never accepts silently
  otherwise. With hints off nothing is detected and the planner deals with it.
- New tabs and popup windows: the reader reads the app's focused window on every build, so the next map after a
  press that opened a tab is the new tab's (live: "Continue" with window.open; the verifier reported `title`).
- "The first one" = the list's first item: item keys (normalised text) are remembered per agent, app and site
  across scrolls; when the first key is above the visible part the reflex scrolls up (gated `scroll`, up to 4)
  and looks again.
- Live smoke (`PAGE=results.html tools/engine_smoke.sh`, self-made page, separate Chrome): map with lists 18-62 ms
  (12 elements, 25 groups, 19 texts), resolve < 2 ms, said -> first action (map + resolve + find + check +
  down/up) 134-259 ms, "click Continue" 356 ms incl. rejecting the cookie banner first; verify ~105 ms to
  `confirmed`. 3/3 right: first option = Morning, cheapest = Noon ($310), Continue after "Reject all".
- After merging engine-core (security re-checks; the smoke Chrome now runs with
  --force-renderer-accessibility): the same 3/3 reflex smoke is right but slower: map with lists 89-359 ms (the
  full tree has more ancestors), the actor's fresh re-find 88-377 ms, said -> first action 0.5-2.4 s. Next: read
  ancestry only for elements that can be list items, and let the actor reuse a map that is younger than ~100 ms.
- Steps log `reflex` line (closed values only): kind, end (done, no_map, no_target, handed_over, ...), list
  confidence bucket (high >= 0.8, medium >= 0.6, low, none), the judged outcome, the consent choice, timings.
- Speed (after the engine-core hit-test merge): the actor reuses the current map for a press when it is the
  judged version, under 150 ms old and the judged node still reads (the element's own re-read and the pre-down
  hit check run as before); otherwise it rebuilds. Lists keep parent links per web area across builds (a
  node's parent doesn't change while it lives; ancestry is only a list hint) and skip text fields. The smoke
  now matches the app: FLAG=enhanced (default) sets AXEnhancedUserInterface like the app's lease; FLAG=force
  starts Chrome with --force-renderer-accessibility. 8 commands each, p50: enhanced map 37 -> 35 ms, find 16 ->
  1 ms, check 55, act 40, request -> first action 151 -> 143 ms; force map 35 -> 39, find 13 -> 1, total 149 ->
  142 ms. The first command of a run is slower (cold page wake: 239-722 ms).
- Security review (engine-lists): consent choices match whole labels only (after normalising); a banner needs a
  cookie / consent word (never "privacy" or "tracking" alone); the reflex never presses a banner button whose
  label carries a send, pay, spend or delete word, and an uncertain or effectful banner press ends the task.
  A reflex press the gate denies, holds or the user declines ends the task with that answer (no planner retry).
  Map texts inside a text field, text area, search field or combo box (up to 8 levels), or with an unreadable
  ancestry, are never sent.
- 2026-12-26, Release 1 check pass 2 (branch lists-pass2, protocol v1.27). Fixes: two-row items (a title row and
  a byline row as sibling rows, alternating shapes) merge, and the main action comes from the head row; a
  list of single short links (×0.3) or a narrow list at the page's edge (×0.5) scores less, items showing
  prices / times / ratings more (×1.5); positions need a real list (>= 3 items whose main action covers the
  item, is the item or repeats; not navigation; not links inside running text; >= 12 % of the page unless
  marked), else the planner's; extremes use the best list that shows the value (fast model when two such lists
  are within 15 %). `map.beyond` (with `text`) finds named controls below the fold; Chrome reports their
  frame clipped to the visible edge (zero height at the bottom), so the brain scrolls most of a page that way
  and learns the page's scroll units from how far the visible elements moved. Off-screen only an exact name
  counts. The actor clicks a wrapped link on its own text first (a two-line link's box centre is a gap where
  only a wrapper answers and nothing happens: DuckDuckGo results were `noEffect`). A `stale` press looks again
  once. Live (separate Chrome 1110x900 at x 0, 12 commands on 5 public sites): 11/12 right end states,
  request -> first action p50 314 ms, p90 527 ms (Next with 2 scrolls 1.19 s). A Teams notification layer at
  x >= 1114 on this Mac made every press there `stale` (the window at the point is not the target's: correct).
- 2026-12-25, click point under click-through windows (branch click-point). A chat app's always-on-screen
  notification window (layer 20, kCGWindowAlpha 1, full screen height over the right side) made the app-at-point
  check answer that app, so clicks that really land in the page were refused `stale`. The window list has no
  "ignores mouse" key and the alpha is 1, so `OwnWindows.clickTarget` asks the system-wide AX hit test
  (`AXUIElementCopyElementAtPosition` on the system-wide element + `AXUIElementGetPid`, 0-70 ms) only when the
  top window is above the normal layer, and takes its answer only when that app has a visible window under the
  point and every window passed over is above layer 0 (no answer, ours, or a normal window between: the top
  window wins). Live (self-made page, separate Chrome, self-made overlay): a clear `ignoresMouseEvents` window
  at `.statusBar` over the page -> both clicks done (confirmed / noEffect as without it); an opaque `.floating`
  window -> `covered`. Another app's window that takes the click on top is now `covered` (map and vision
  paths); no window there stays `stale` (`app_at_point`). Not changed: the act path's pointer-click fallback
  (`PointerAim.clear`) still uses the window list only.
- 2026-12-25, DuckDuckGo HTML result clicks (time-boxed): not reproduced. Separate Chrome, public page, map probe
  `click:page` on result links: GET results (`/html/?q=dubai+weather`, links go through the `duckduckgo.com/l/?uddg=`
  redirect) 2/2 `confirmed` (effect `title`, verify ~105 ms, landed on the target site); POST results (the page's
  own search form; links point straight at the site) 1/1 `confirmed` (effect `address`, verify 434 ms). Link
  frames are the title text's box, so the click point is on the text. One first try came back `covered` while
  Stage Manager had moved the window into its strip (the user was working; not an engine fault). Open
  suspicion: `MapVerifier.judge` returns `noEffect` once nothing changed for 800 ms even when `expected` is
  `page`, before the loading-aware 10 s page deadline; a navigation whose response takes longer than ~800 ms
  (slow network, the redirect hop) changes nothing in AX before it commits, so it would read as `noEffect`.
  Next: measure on a throttled network whether Chrome's AXLoadingProgress / AXLoaded shows the pending
  navigation before commit; if it does, keep waiting while loading for `page`.
- 2026-12-26, lists-pass2 after merging click-point (v1.27 on top of main's 26): the same 12 commands on 5 public
  sites, full width (window 1200 wide at x 80, over the Teams click-through layer at x >= 1114): 11/12 right,
  request -> first action p50 277 ms, p90 307 ms, no `stale` / `covered` (Login and the rightmost book press
  through the layer). Pinned clear of it (1110 at x 0): 11/12, p50 249 ms, p90 286 ms. The miss in both is
  "click History" after "click Contents" hid the contents (Wikipedia remembers that), so no exact "History"
  link existed; alone on a fresh article it picks the contents' exact "History". Next / Login still verify
  `uncertain` (the page loads after the 1.6 s verify window).
- 2026-12-26, Release 2 items 1, 2, 4 (branch r2-stream, no protocol change). **Streamed plans**: the project
  calls the Messages API over its own httpx SSE core (no Anthropic SDK; `http_stream.EventReader` is now
  generic). `AnthropicCuProvider.step_stream` reads the computer-use reply as a stream and yields each
  `tool_use` at its `content_block_stop`; `hc.cu.streamed` runs it through the same `Runner.run` (gate,
  ticket, client) while the model writes the next. Batch rules apply as calls land, plus one new one: a step
  that changed nothing halts the rest (later steps were planned blind). A `refusal` stop reason is known only
  at the end: steps already run stay. `cu_end.stream_call_ms` / `stream_step_ms` = model call -> first call
  complete / first step started (offline fake only; live not measured yet). `streamed=False`
  (AnthropicCuConfig.streamed) or a client the core refuses keeps the whole-reply call.
- **Opening clause on the stable partial**: `hc.engine.opening.lead` reads "open|launch|go to|switch to <1-4
  words>" at the head of a partial; when more words follow a joining word (and, then, comma) the clause is
  closed and gets its own settle timer (0.5 s) that the growing partial doesn't reset. Then (same guard as
  ADR 0086 on the whole partial: >= 3 words, no hold word, Atlas quiet) one step built from the words, never
  by a model: a host ("github dot com") -> `open_url` front page, else `launch <name>` (the gate resolves
  exact installed names only). Nothing posted -> the clause alone goes to the planner as an early opening.
  The final's task never adopts that history: fresh screenshot plus a note of what ran; a simple rest ("...
  and click Sign in") runs as a reflex. A later hold word ("open YouTube and... no wait") drops it. Search
  navigation and every click/type still wait for the final (security pass M2: front pages only). Replayed
  recorded partials (150-250 ms apart): first action 0.7-1.5 s before end of speech, 1.9-2.7 s before the
  final; `cu_end.partial_action_ms` = clause stable -> first early action.
- **Corrections**: the resolver strips leading no / not that one / actually / sorry / I meant / instead (and a
  trailing instead) and marks `correction`; after a confirmed reflex press that opened another page (address
  or title, < 60 s, same app) the reflex goes back first (`cmd+Left`, gated; Chromium and Firefox; Safari
  may not, then it reads noEffect and the planner takes over) and waits for that page's title before
  choosing again. "back" alone is that one step. Speech with "instead" while a task runs now replaces it
  (carrying its text), instead of joining.
- 2026-12-26, Release 2 (r2-verify), slow navigations. Measured live (separate Chrome, quotes.toscrape.com
  Next): Chrome never shows a pending navigation in AX (AXLoaded 1, AXLoadingProgress 1, AXElementBusy 0, the
  toolbar's Reload button keeps its title throughout); the map's old AXWebArea keeps answering `ok` with its
  old AXURL and controls after the navigation replaced it, so the verifier saw only a focus change and said
  `uncertain` at 1.6 s. The new web area appears ~0.3-0.8 s after the click, first without an AXURL. So
  `MapVerifier.facts` re-finds the window's web area on every poll (`MapReader.find`, ~40 reads in Chrome); no
  web area / one without an address / AXElementBusy / AXLoaded false / AXLoadingProgress < 1 / a "Loading"
  window title is "navigation pending" (up to the 10 s page deadline, never `noEffect`); a new loaded web area
  is `address` even at the same URL (a reload or a form posted to itself; no new MapEffect, so no protocol
  bump). A page whose only change is the focus waits 3 s quiet (a slow server shows nothing before commit).
  The waiting state is the brain's: `map_run.waiting` puts "Atlas · Waiting for the page" at the cursor after
  1 s of a `page` press and puts the step's label back after. Live, 12 commands on 5 sites, full width: Next
  `uncertain` 1616 ms -> `confirmed` (address) 607 ms; Login `uncertain` 1669 ms -> `confirmed` 1063 ms.
- 2026-12-26, extremes over the whole list (`hc.engine.sweep`). Chrome moves its accessibility frames ~0.55 s
  after a wheel scroll (frozen, then at once; measured by polling the map after a scroll), so a map right after
  a scroll shows the old places and a press on them is `covered`. The sweep looks again (0.15 s apart) until
  the page moved at least half as far as asked, or after 3 looks two agree (the end of the page), at most 5.
  Positions are kept in page px, re-anchored on items seen before (their page place is known), so a scroll
  measured on no shared element doesn't drift. An item clipped at the view's edge loses text: a re-sighting
  with the same value overlapping on the page is the same item (else it would tie with itself). Caps: 3
  scrolls down, 60 items, 2 scrolls back. Live (books.toscrape.com): before, "the cheapest" pressed Sharp
  Objects £47.82 (the cheapest of the 4 visible) in 175 ms; after, Starving Hearts £13.99 (the cheapest of
  16-20 read over 4 screens) 3/3, ~2.4 s to the press.
- 2026-12-26, Release 2 forms (branch r2-forms, protocol v1.28). `map_act` gains `choose` (value) and `set`
  (on | off), run whole on the client so lists are polled locally and values never leave the Mac: a native
  select's NSMenu sits in the window's AX tree outside the web area (found by a bounded walk, its items pressed
  by real clicks; then wait for the menu to fade, or the next press is `covered` / swallowed); a custom listbox
  or suggestion list is found by pass B with the value (hits climbed to AXPress, near the control, new since
  before the action, never inside the control or a field), chosen exact > starts > contains then reading order,
  and pressed only once the best option reads the same on two polls 100 ms apart. Suggestion fields are typed
  one key per event; no list within 1.5 s (popup / autocomplete attributes) or 0.6 s (plain field) means the
  typed text is the result. Choosing into a text field is judged by the gate as typing (`put`), so card-number
  and credential rules apply; elsewhere it is a pick of the value. `set` reads the state first and never
  presses a radio to unset it.
- Typing: Chrome dropped a select-all right after the focusing click (the text went into the middle of what the
  field held: "Dubai (DXBDub)"), so select-all is now confirmed (AXSelectedTextRange covers AXNumberOfCharacters)
  and retried, else nothing is typed. A retype over a field that already contained the text confirms on the
  changed value (the verifier compared "contains" only).
- Dates: a native `<input type=date>` is AXDateField with three AXIncrementor segments (named "Day / Month /
  Year <label>" in English; else the locale's order); Chromium's hit test at a segment answers the field or the
  segment, so the field is clicked inside the first segment's box and the digits typed. A text field gets the
  placeholder's format (else the locale's) and must read back as the date. A read-only field is `noEffect`; the
  brain then works the calendar (hc.cu.form_dates): heading "<Month> <Year>", the leftmost / rightmost controls
  on its row inside its picker (same ancestry: a calendar button of the next field lay under the picker on the
  heading's row and was `covered`), a day named with the full date beats a bare number, a bare number counts
  after the month's "1". Month arrows redraw only texts, which pass A doesn't see: an `any` click now also
  digests the visible static texts within 300 pt of its target (local only), so such a redraw is `layout`
  (before: `noEffect` after ~830 ms per month); the heading is still checked.
- Chromium's AX hit test over a freshly shown absolutely placed picker answered controls beneath it at some
  points of a small button (the centre gave the field below): the click point now also tries the quarter points
  (strict: the target or inside it only).
- Live (`PAGE=forms.html tools/engine_smoke.sh`, separate Chrome, self-made page): 13/13 right end states.
  Said -> done: suggestions 840-890 ms (typing one key per event ~250-330 ms, list settle ~350-520 ms), native
  select 890 ms (menu fade ~500 ms), custom listbox 540 ms, checkbox / radio / switch 220 ms (already set: 23 ms,
  nothing pressed), native date 270 ms, typed date 280 ms, calendar pickers 1.8 s (1 month) and 3.1 s (3
  months); a password field is never a target and `choose` / `type` on one is refused `secure_field`.
- 2026-12-26, forms after the security review (HIGH): the client presses a list option itself only when it is
  an exact native menu item the menu shows; any other match is left showing (`uncertain` + `dialog`) and the
  brain presses it as its own gated `map_act` (hc.cu.form_options: option-like roles near the control only, its
  own label and near words judged; an uncertain effectful press ends UNSURE). An exact item scrolled out of a
  long native menu (years) is chosen by closing the menu and typing its name on the focused select (its own
  type-ahead, never Return), then the value must read as that name. Planner `choose` / `set` refuse other roles;
  `choose` into a search box types plainly.
- Fill requests ("fill first name Anas, last name Khan, gender male, date of birth 3 January 1990",
  hc.cu.form_fill): one gated step per part in order, no planner turn; the field words are the longest start of
  the part naming a control's label or a radio / select group's `near` (fieldset legend). Radios by group ->
  `set on` the value's radio; three selects (day / month / year, by their names else in order; month by name,
  then short name, then number); one date field -> `choose` ISO (masked text by placeholder, native date
  segments, a read-only field's calendar: month / year selects when the picker has them, else arrows). The
  first part that fails stops with "Stopped at <field>: <why> (filled ...)".
- Gate finding (not changed: what the agent may do alone is the human's call): picking a 4-digit number in a
  select named "Year" reads as money (`always_confirm.spend`, the "/year" price reading), so a date-of-birth
  year select asks the user first; a date field (`choose` of an ISO day) doesn't.
- Live (tools/engine_smoke.sh, probe as its own gate): forms page 13/13; profile shapes a-d (three selects +
  radios, masked MM/DD/YYYY + gender select, native date + radios, read-only calendar with month / year selects
  + gender select) 4/4 filled right, 2.9-6.0 s for four parts (text fields ~0.6 s each waiting for a list).
- 2026-12-26, Release 3 item 1 (branch r3-native, protocol v1.29): the same engine for Mac and Electron apps.
  **Native windows**: an app that is not a Chromium browser or an Electron app (bundle shape) and whose focused
  window has no web area covering >= 60 % of it is mapped at once (no 400 ms wait) by a breadth-first walk:
  600 nodes, 800 ms, per-element timeouts, tables and outlines by `AXVisibleRows`, scroll areas clip their
  insides, rows named by their cells' first text (inferred), static texts kept for Lists, small web areas inside
  (a help pane, the fixture's form) add their own pass A and keep real clicks. A web host's window without a
  page maps natively after its wait. `MapReadCache` reads each element once per build / refresh / verifier
  poll (AX answers from some apps take ms each). Status stays `ok` (no new readiness).
- Native press: a native control of a pressable kind that lists AXPress gets one AXPress (route `press`, one
  call, `cannotComplete` may have pressed so the verifier judges, never retried), behind the same checks as a
  click's first event; rows, cells and fields get the real click (§ 10.5 unchanged for web content). Menu bar
  commands (`map.menus`, or a named search on a native app) are always AX-pressed, never clicked: closed
  menus' items have empty frames, and AXPress on a closed menu's item runs it (live: fixture File > Add row,
  spike Items > Show Sheet / Remove Last). The system's first menu is never listed. Shortcuts come from
  AXMenuItemCmdChar / CmdModifiers (shift 1, option 2, control 4, no command 8) / CmdVirtualKey, in the key
  grammar; punctuation keys have no name there and are left out (`cmd+,` reads as none).
- Native verifier: windows + sheets (a sheet is a child of its window and becomes the focused window: count
  both, else "Show sheet" read `title` only and was `uncertain`), the target's value / selection / setting
  (pop-up item, slider) and its own menu opening or closing (`control`), the window title, more controls
  (`dialog`), the controls' fingerprint, the static texts' digest (a status line, a counter) and the tables'
  `AXRows` counts (a row added below the fold) as `layout`. A walk cut by time has no fingerprint.
- Lists: a native row is an element and the ancestor of its cells' texts; it is given that group as its own
  (else the brain found the rows twice and called the two lists ambiguous, confidence 0.5); live the fixture's
  outline and Music / Settings sidebars are one list at 0.91-1.0.
- Electron: `CuWebFlag.prepare` leases `AXManualAccessibility` on every map read of an Electron app (same lease,
  journal and release rules as Chromium's flag); pass C's `AXEnhancedUserInterface` stays Chromium only. The
  web path (search, real clicks, verifier) is unchanged for them.
- Measured read-only on this Mac (busy: other builds running, so ranges are wide): native maps without menus
  WhatsApp 120-190 ms (23 elements), Calendar 30-80 ms, Preview 110-300 ms, Music 165-340 ms (28, 12 rows),
  System Settings 0.8-1.9 s (its panes are remote views that time out; the walk is cut by the deadline); menus
  add 80-180 items and 50-1500 ms. Electron web maps Granola 35-76 ms (43 elements, lists 0.81), Teams' web
  view 20-66 ms (18). Cursor read `ready` with 0 visible controls: its window was in the Stage Manager strip,
  not on screen (visibleOnly search). Live on self-made targets: AXPress steps 125-310 ms said-to-verdict
  (act 1-260 ms: a sheet's animation blocks the app), row clicks ~245 ms, pop-up choose ~740 ms.
- Not done / known: WKWebView's hit test inside the fixture's small web form answers a group that lists AXPress,
  so a real click on its checkbox is `covered` (the same before this change); acting on a live Electron app was
  not tried here (only read); a native window's unlabelled title-bar buttons stay unnamed.
- 2026-12-26, r3-native security review fixes. HIGH: menus never carry window titles: a menu's last section
  holding an item named like one of the app's windows or with a window mark (AXMenuItemMarkChar) is the window
  list and is dropped whole, and any item named like a window too (a private window behind the front one was
  listed by its title). The app menu's submenus (Services) are not listed. MEDIUMs: an AXPress error other
  than "unsupported" / "gone" may have pressed and is judged by the verifier; a menu command is pressed only
  from its open menu (the menu bar item and submenu are AX-pressed open first so AppKit validates the item; the
  item is re-read, refused when now disabled, and the menus closed with Escape on any refusal; live 20-95 ms
  extra); its own state changes are not its effect; a native press under a sheet or behind another window of
  the app is `covered`; shortcuts of commands that send, pay, delete, quit, close or sign out are not shown to
  the planner; the Electron flag is never set on a capture-excluded app.
- 2026-12-26, Release 3 items 2-3 (branch r3-vision, protocol v1.30). **Vision route** (§ 10.7, hc.cu.vision_point,
  hc.engine.vision): a reflex "click <name>" with no target on the map asks the computer-use model (its own
  connection, `AnthropicCuProvider.point`: no tools, one image, <= 60 output tokens) for one point + confidence
  in a crop of the web area's visible part (the turn shot's new `display` size maps the map's points onto shot
  pixels; the client's zoom, one JPEG). The hit test at the point must agree: a labelled element with another
  name, a field, a secure element or nothing readable is never clicked; unlabelled (canvas, svg icon box, image)
  or named as asked goes through the gate as the vision `left_click` with those hit facts. The effect is the
  client's window-changed answer, else the same crop again (pixels: weaker evidence); nothing: the planner's.
  Spend is its own `vision` role (cost line, `cu_end.vision_calls` / `vision_cost_micro_usd`).
- Sliders (`slide`) use real input only: the map's AX seam is read-only and § 2 replaces AX actions on web
  pages, so AXValue (settable in Chrome) and AXIncrement are not used. A click on the thumb where the value is
  focuses it (changes nothing), then Home / End for the ends, else one arrow measures the step and the rest are
  pressed (<= 120), else the thumb is dragged; the value must read as asked (within half a step). Live: 30% of
  0-100 (20 arrows) ~500-650 ms, 200 of 0-500 step 10 ~310-430 ms, max ~160 ms.
- Hover menus: the trigger is often a plain text in a plain div (no AXPress, not in pass A), so `map.plain`
  keeps named hits without a press action (`press: false`, never pressed by name) unless they are a pressable
  control's own text; a pressable ancestor with another name is a delegated handler (a sortable `ul`), its items
  still count. `hover` = clear point + move (no button), expects `menu`; then a fresh map for the item, pressed
  as its own gated click (the item the hover brought wins). A menu already open (an earlier hover) reads
  no effect and the item is still looked for. Live: hover 340 ms (confirmed `dialog`), hover + Pricing ~725 ms.
- Frames: Chromium's pass A already crosses into same-origin and cross-origin iframes (OOPIF) and their frames
  are global points; `AXFrameSearchKey` lists each frame's own AXWebArea, and an element whose centre is in one
  and has it as an ancestor (<= 12 levels) is `in_frame` (shown to the planner as "in a frame"; bound into the
  gate's args). `near` already stops at a web area. Clicks in both frames confirmed live.
- Drag (`drag`, `map.also` finds both ends in one map): both ends get a click's clear-point check and must be on
  the judged app; press, a 6 pt start move, 16 steps of 15 ms, 60 ms settle; right before the release the drop
  target must still read with its judged role / label / secure flag and the drop point still be on the app,
  else the drag moves back and releases where it began (`stale`). The gate judges a drag on the drop target
  (where it lands decides: a bin is a delete) with the dragged label as near text. Found and fixed: the
  ledger released a held button at the DOWN's point (the up takes the held entry's location), so every drag
  (the vision `left_click_drag` too) dropped where it started; `HeldLedger.moveHeld` now records the drag's end
  before the release. Live: list reorder and file-onto-bin ~620-730 ms, `confirmed` (`layout`).
- Live run (separate Chrome, controls.html): 11/11 right end states. The vision route ran with the page's own
  layout as the point (no API key in the environment: the keychain item would have prompted); the crop -> point
  -> hit check -> click path itself took ~40 ms (canvas `AXImage`, svg icons `AXImage` inside an unlabelled
  group: both `unlabelled`). Per vision call (estimate from the crop size): the client's zoom of a 1150 x 632 pt
  page is a 1024 x 563 JPEG, ~770 image tokens + ~300 prompt tokens in, ~25 out: ~0.24 cents on Sonnet 5.6
  ($2 / $10 per M); the model's latency live is still to measure.
- 2026-12-26, r3-vision security review fixes. Vision runs only when nothing on the map has the name (several
  candidates or a disabled one never go to the model's guess) and never for words that name a send, payment,
  spend, submit or delete or show money (an unlabelled canvas point gives the gate nothing to read: the
  planner's turn); the hit test runs again right before the gated click and must still agree; pixels alone
  never confirm an effectful click, nor a region that changed by itself between two crops before the click.
  A drag releases only while the judged drop target (or the dragged element itself: a sortable's live
  preview) still answers at the drop point; a halt or a failed check moves back to the start first and
  releases there; a slider thumb drag checks its release point the same way. A slider's value is also the
  gate's `item` ("$500" on a tip slider asks). Live re-check: the three drags, the slider, the hover menu and
  the canvas click still right (drags 620-690 ms).
- 2026-12-26, Release 3 item 4 (branch r3-remove-old): inventory of the old way of reading and clicking.
  - **Old planner path** (`acting = "ax"`): `run_once._turn` -> `observe` (client full tree walk: HCAccess
    Walker*, ObservationRows, ObserveService) -> ElementTable -> `hc.prompts.planner` -> line grammar
    (`hc.lang`: tap / put / pick on element refs) -> `act` (ActChecks re-walks the whole tree before every act,
    then ActExecutor: ClickLadder AXPress / ancestor AXPress / row select / AXShowMenu / pointer, FocusFirst,
    TextType / TextSet / TextInsert / TextRestore, ReadBack ladder at 0 / 8 / 55 ms) -> step_check fingerprint
    re-plans, tap_fallback, input_front, retarget, verify_step settle, AX undo (`hc run` only). Brain ~950 LOC
    AX-only by imports plus ~4k LOC of AX branches inside shared session files; client ~5k LOC (HCAccess walk
    and read-back ~1.4k, HCClient Act* / Text* / ClickLadder / PointerClick / ObserveService ~3.6k); tests
    ~37k lines brain (lang, prompts, most of unit/session, 36 e2e files, redteam via `parse_line`) and ~10k
    lines Swift (HCAccessTests, Act* / Text* / Probe* in HCClientTests); protocol `observe`, `observation`,
    `act`, `act_result` + 114 fixtures.
  - **Still reachable before this branch, and from where:** every task whose routing has no `acting` line,
    which is every app install (RoutingRender writes provider + model only; the default was "ax"); every
    non-Anthropic provider (vision is refused for them); Private mode (run_once forces AX: CuScreen refuses
    capture in Private mode, no per-app filter yet); `hc run` and `hc observe` by default; all e2e tests and
    `make bench` (FakeProvider line scripts). Only a hand-edited `acting = "vision"` (the human's Mac) ran the
    engine, and the app's next model-setup Save drops it.
  - **AXPress on web content:** only the old `act tap` (ClickLadder rungs 1, 2, 4 have no web check). The map
    path AX-presses only native controls and menu-bar items; the vision path never presses.
  - **Not old engine, kept:** HCBridge (the brain <-> client socket, not a browser bridge; the browser bridge
    lives only on branch `browser-bridge`), Fingerprint / HitAncestry / WalkFrame / AXRoles (the vision hit
    test), RealAXPressBackend (the cu path's AX reader, the map's native press), LiveHandler arm + ArmTag +
    ActPath.heartbeat's sleep-gap check (every path's Live arming), ObserveService's Private latch, ClientExit
    and queue (apps, task cancel, AX flag lease).
- R3 item 4 step 1: an Anthropic planner now acts through the engine (`acting` defaults to "vision" for
  `[planner] provider = "anthropic"`), so the app's own model-setup file runs the live map, reflexes and the
  computer-use loop; `acting = "ax"` opts back out. Other providers and Private mode still have only the old
  planner path (see the end of this list).
- R3 item 4 steps 2-3: a tap on a walked web element (the old `act` path) skips the click ladder's AX rungs and
  takes the real pointer click (no AXPress on web content anywhere now). Fixed waits replaced by signal polls:
  our step column stepping aside before a map / vision click (10 ms polls, was a fixed 80 ms), and the vision
  route's pixel re-check (looks every 0.1 s up to 5, was one look after 0.35 s). Kept as fixed on purpose: event
  pacing (15 ms move / down / up, drag steps, 60 ms before a drop, 12 ms click hold), the pasteboard restore
  (250 ms: the target app reads it asynchronously, no signal), the Space switch (300 ms: CuChange returns at the
  first change, mid-animation), form_dates' retry after `covered` and the sweep's look gap (bounded re-looks).
- **What stays of the old path, and why (not removed in R3):** the line-grammar planner, the full observe walk,
  ActChecks' re-walk before each act, the ladder for native targets, read-back and AX undo. They are still the
  only acting route for (1) non-Anthropic planners (OpenAI, Gemini, OpenRouter, Ollama, LM Studio, vLLM: there is
  no computer-use adapter for them) and (2) Private mode (CuScreen refuses capture; no per-app capture filter).
  Deleting them removes acting from both, which is a product call for the human. Ready to delete once decided:
  brain `hc.lang`, `hc.prompts.planner` / budget, run_once `_turn` and helpers, turn_feed, step_end, run_cost,
  step_check, tap_fallback, input_front, focus_put, retarget*, verify_step.settle, AX undo; client Walker* /
  ObservationRows / ReadBack* / SecureGuard / GenCounter, Act* / ClickLadder / PointerClick / FocusFirst / Text*,
  ObserveService's observe handler (keep its latch, ClientExit, queue); protocol observe / observation / act /
  act_result; ~37k lines of brain tests and ~10k of Swift tests move to the engine or go. Dev tools kept:
  hc-focus-probe (it refreshes the omnibox pins the gate uses), hc-ax-probe-check, hc-reach-check.
- 2026-12-26, pre-launch seam review fixes (branch prelaunch-fixes, protocol v1.31).
  - **HIGH 1, spoken secrets** (§ 9): `hc.core.withheld` is the one pure scrub, applied to partial and final
    text before every model call: the early opening (`prewarm.begin` / `begin_clause` / `claim` and
    `early_plan` skip the prewarm entirely and drop a running one when a partial or final holds a secret), the
    loop's opening and follow-ups (with a note telling the model never to type a withheld value), every
    computer-use turn (`prompt.withhold` right before `step` / `step_stream`: recovery, results, re-plans),
    the fast pick, the vision point and every text-model request (`stream_turn`: old planner, decisions,
    asked read); `redact.scrub_text` withholds them from log lines too. Patterns: a Luhn-valid 13-19 digit
    run starting 2-6 (spaces / dashes; also a stretch of whole groups, so "card + CVV" is caught) -> `[card
    number withheld]`; 4-8 digits (3 after CVV / CVC / security code) after a code word, up to three linking
    words between -> `[code withheld]` (zip / area / promo / order / tracking ... code is no code word); the
    words after "password / passcode is" (or "type / enter / with my password X", or a bare next word holding
    a digit or symbol) -> `[password withheld]`. Spoken digit words are not read (the recognizer writes
    digits). The local form-fill / reflex path keeps the real value; the gate still denies typing it
    (`deny.credential` / `deny.payment_step` now answer "I won't type card numbers, codes or passwords; please
    enter it yourself.").
  - M(a) a calendar-picker press the gate denied / held or the user declined, or an UNSURE one, ends the task
    (form_dates.Ended), never the planner. M(f) the same for a consent-banner press.
  - M(b) `MapStore.refresh` drops the app's maps and stops watching when its window turned private; the
    speech-hint labels skip a private front window. M(e) page-label hints are one word or a two-word name and
    never carry a send / pay / delete / transfer word.
  - M(c) v1.31 `map_element.subrole` -> `TargetInfo.subrole`: an AXCheckBox / AXToggle (aria-pressed button,
    native toggle button) is judged as a button, never an entry control or a consent box.
  - M(d) a reflex or vision press that handed over uncertain / with no visible effect is named (fenced as
    screen data) in the planner's first turn, like the early clause note.
  - M(g) a plain opt-in checkbox / switch with no grant word asks when its label or near text has a sharing /
    subscribe / marketing word or a price (`grant.opt_in_box`; unticking never asks; a terms box keeps ticking
    on its own when only a checkout total sits beside it).
- 2026-12-26, editing and compound fills (branch fix-editing, protocol v1.32), from the launch test (appending
  failed 5/5, a flight-form fill gave up twice).
  - **Root cause, appending:** a click into a note body or a text area changes only the caret. The vision
    loop's "did anything change" snapshot (`CuSnapshot`, ADR 0082) hashed roles, labels, frames and counts,
    so `changed: false` -> `state.unchanged` -> no progress, "the screen did not change" to the model, and
    the task ended `no_progress` / `could_not` ("I pressed the key but nothing changed" after cmd+Down). The
    map verifier likewise dropped the focus landing on the clicked element itself, so `press` into a field
    was `noEffect`. Fix: the snapshot also carries the focused element's selected range and character count
    (never text; nil for a secure field), and the map verifier counts the focus landing on, or the caret
    moving in, a text target as `focus` (a button's focus still isn't). Live: a click into a text area went
    `noEffect` -> `confirmed` (focus) in ~110 ms, Chrome and TextEdit.
  - **v1.32 `append`** (`type_into` with `at_end`, `new_line`): focus, cmd+Down until the caret reads at the
    end (3 tries, else `failed`: never typed mid-text), shift+Return for one leading "\n" (text areas only),
    type with no select-all, then read back: the count grew by the text and the caret is at the new end (and
    a value under 4000 characters ends with it). Gate: `put` at `end`, member `map.append` = typing; a line
    break is judged like any typed line break (may ask outside editors: unchanged rule). Live
    (`PAGE=editing.html tools/engine_smoke.sh`, separate Chrome; a self-made TextEdit doc closed unsaved):
    one-line field, text area, content-editable box and TextEdit body 5/5 + 3/3 `confirmed`, 87-380 ms.
  - **Root cause, forms:** the planner's `choose` on From left its suggestion list showing (security review:
    the brain presses options) and got "press the option yourself"; it went on to `choose` To instead. The
    list lay over To and Chromium's stale hit test let the click through: it landed on the list ("Dubai
    (DXB)" chosen into From), focus never reached To, `failed`. Reproduced live on forms.html. Fix: the
    planner's `choose` now presses the matching shown option itself (hc.cu.form_options, its own gated step;
    the planner's map ids are kept). The 153 ms give-up was the fill parser: "fill in this flight form:"
    made "flight form" a field. Fill now takes "<words> form", drops "Don't ..." sentences, cuts "from Dubai
    DXB to London Heathrow" at the next exact field name once a value came before it, takes the value said
    first ("Business cabin", "window seat") and "tick / untick X". A multi-word value that lists nothing
    ("Dubai DXB") is retried with its first word in a field that says it has a list, and an option holding
    every word said matches. Live: both launch wordings fill all five fields right (3.9-6.8 s); forms.html
    13/13 still right.
- 2026-12-26, launch-test fixes (branch fix-planner, no protocol change). **Planner `pick`**: a map tool
  (`which`: first..fifth, last, nth + `n`, cheapest, priciest, earliest, latest, shortest, longest,
  best_rated, worst_rated; `open: true` presses at once) runs the reflex's Lists + sweep for the planner
  (hc.cu.map_pick), one prompt line says to use it instead of scrolling and reading. **Simple compounds**
  (hc.engine.chain, hc.cu.reflex_chain): "add the cheapest to the basket", "go to <host>, open the first
  and click X" run part by part with no planner call; "add <item> to <place>" presses the item's own
  "add to <place>" when it has one; a part that hands over gives the planner a note of the parts done.
  **Corrections after planner picks**: a planner map press of a link (or of what `pick` chose) that opened
  a page and a planner click in a browser (page from the screen context, effect unknown) are remembered;
  "no, the second one" backs (up to 3, each only after the last landed elsewhere) until that page (site +
  title, a window title may carry a suffix) is in front, else hands over with a note. **Sweep**: an item
  clipped at the view's edge (shorter than the list's tallest) is never pressed; it is scrolled back to
  first (live: the cheapest book in a row cut by the top edge mapped with only its "Add to basket").
  **Already satisfied**: a closing sentence with no step ends Done (result `done`, never nothing_planned).
  Live (separate Chrome, real map + actor via hc-map-check, scripted planner, books.toscrape.com and
  DuckDuckGo HTML): cheapest over the whole page = the £13.99 book (15-20 items over 4 screens) every
  run; "add the cheapest to the basket" 1.0-2.7 s, first action 120-150 ms, 0 planner calls; "go to
  books.toscrape.com, find the cheapest..., open it and add it..." opened it in 2.9-4.5 s (the product
  page has no Add to basket: handed over with the note); planner `pick cheapest open` 1.9-2.5 s, first
  action 63-92 ms; "no, the second one" after a planner click 1.4 s (back 850 ms) and "no, the third one"
  after a pick 1.1 s, both on the right result. Many runs ended `covered` while another app's window
  (a Calendar stage, a SecurityAgent dialog) was over the test window: correct refusals. Gate finding (not
  changed, the human's call): a link titled "... Trilogy, #1" reads as money (Po symbol beside a digit),
  so opening that book asks `always_confirm.spend`.

- 2026-12-26, launch-test fixes (branch fix-actions, app channel 1.17, protocol v1.33).
  - File tasks ended "something went wrong inside handcuffs" although every step went through: the progress
    feed had no app verb for a `file` (or `integration`) step and counted each one `internal`. New app-channel
    verbs `file` / `integration` (label always null).
  - Steps log: a step whose card ended without a Yes left no `cu_step` line. Every gate decision is logged now;
    `asked` = approved / declined / timeout / stopped / cancelled. The WhatsApp typing ask reproduced at gate
    level: the compose field's name was a localized format string ("Message ⁨+91 ...⁩", FSI/PDI
    isolates), which the name floor read as bidi (`name_floor.unknown`). Typing into an editable field ignores
    isolates in its name; RLO/RLE still ask, presses still read every bidi control.
  - "Undo that": `files undo` (hc.cu.files_undo) takes back the newest recorded change through the gate:
    rename / move back, `put_back` from the user's own Trash (new op, v1.33), a created folder trashed only while
    empty, a created zip only while it is the same file (its dev:inode, stat'ed right after it was made).
  - Hands check: a modifier held with no user input (stop tap: keys, clicks, moves, scrolls) for 2 s is stuck and
    ignored (a lost left-Shift up blocked every step as `user_active`); a chord modifier of ours is released by
    the ledger (one marked key-up at the HID tap). Keys and buttons still always count.
  - Window tool: every move checks its effect (minimized count up, AXFullScreen, frame within 16 pt) and falls
    back (AXMinimized -> the minimize button -> cmd+M; full screen -> ctrl+cmd+F; frame: size, position, size,
    twice), else `failed`. Stage Manager's strip isn't modelled: a tile it moves is reported, not called done.
  - Task bar: a bar opened over handcuffs uses the front app at submit, else the last task's app (never over the
    user's own pick); a task typed while the brain starts is sent once it is ready; between utterances in
    listening mode a typed task goes.
- 2026-12-26, fix-actions security review. HIGH: the hands check called a modifier "stuck" after 2 s with no
  other input, so a modifier the user was holding could be ignored (and released if we had ever chorded it).
  Now the stop tap also listens to flagsChanged (and trackpad gestures, as pointer activity); ScreenOwner keeps
  each modifier's last down and whether it was our marked event. A modifier is ignored and released only when
  its last down was ours, it is a chord modifier the ledger posted (once: `chorded` clears on release) and it has
  been down 2 s with no user down since; any other modifier is the user's however long it is held (a key stuck
  by something else still blocks: fail toward busy). The act path reads any modifier as the user again.
  MEDIUMs: a window route that acted but showed no effect ends `failed` (no second minimize, no ⌃⌘F toggle;
  the next route runs only when one couldn't act); the task bar shows an app it resolved at submit before
  sending (the next submit sends) and a task queued while starting keeps the app shown then; undo moves back /
  renames back / puts back only the same item (dev:inode from the stat before the change, bound into the undo's
  stat or, for `put_back`, re-checked by the client: `stale`); an overwrite's replaced item stays in the Trash.
