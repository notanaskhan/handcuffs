# Progress log

Newest entries at the bottom. Each session appends: date, feature worked on, what changed, evaluator verdict, what's next, anything blocked or needing the human.

---
## 2026-12-16 — Direction set (pre-Stage 0)
- Kit moved to repo root, git initialised.
- Product direction decided with the human and written into `docs/project-brief.md`: one fast, named agent (speed first), multi-agent-ready data model with multi-agent opt-in/experimental later, any model per job (default: cloud planner, local STT + decisions), honest benchmarks/self-test/cost disclosure, design direction "playful agents, serious controls" (character = cursor, permission labels).
- Freefall: reference only, copy no code or product surface. Reviewed its history to 2026-12-16 (v0.2.0; already has saved-task replay and opt-in local models, single acting turn per session).
- Added Stage −1 (background-mode spike) to `docs/workflow.md`.
- Next: run the spike → `docs/spikes/background.md`, then Stage 0 with the planner.

## 2026-12-16 — Spike part 1: read-only background probe
- Granted Accessibility to Cursor (Full Disk Access is not needed; the human can revoke it).
- Ran `spikes/background/probe_read.swift` + `probe_enable.swift` on WhatsApp, Granola, Cursor. Results in `docs/spikes/background.md`.
- Key findings: only current-Space windows are reachable; reading never steals focus; Electron apps need `AXManualAccessibility` (Cursor 24→500 elements) and some (Granola) stay opaque → need a vision fallback.
- Next: spike part 2 — live AXPress / AXValue on throwaway docs (Notes, Safari, Finder, Mail draft, one Electron app) with the human present.

## 2026-12-16 — Spike part 1b + part 2 prep
- Probed native apps (Notes, Finder, System Settings, Activity Monitor). Full AX walks of list-heavy apps take seconds (Notes ~8–10 s); walking only visible table/outline rows brings every app under 300 ms. Recorded as findings 5 and 7 in `docs/spikes/background.md`. `probe_read.swift` gained `--roles` and `--visible`.
- Wrote `spikes/background/probe_act.swift` (AXPress / AXValue set, dry-run default, `handcuffs-spike` marker required) and a Safari fixture page. Not run live yet.
- Next: human sets up throwaway targets and confirms; run part 2 live on Safari fixture, TextEdit, Notes, Finder, Mail draft, Cursor.

## 2026-12-16 — Spike part 2: live background actions (autonomous)
- Human approved autonomous live actions on agent-created `handcuffs-spike` targets with cleanup; `docs/workflow.md` Stage −1 updated.
- Ran `probe_act.swift` (added `--undo`, `--strict`) on Mail, TextEdit, Notes, Safari, Finder: all actions ran without stealing focus; Safari web-input set silently failed; AX edits are not undoable; Stage Manager hides background-opened windows. Findings 8–14 in `docs/spikes/background.md`.
- Cursor live test not run: blocked by the auto-mode guard (it's the user's working app). Left the scratch tab `handcuffs-spike.txt` open in Cursor.
- Cleanup: TextEdit/Safari/Finder windows closed, Mail draft moved to iCloud Deleted Messages, note in Notes "Recently Deleted".
- Next: Stage 0 with the planner.
- Decisions: ADR 0001 (Stage Manager: never change settings; act in background when reachable, otherwise disclosed brief bring-forward). Electron live test deferred (Cursor off-limits; Antigravity stand-in stuck on first-run screen).

## 2026-12-16 — Spike part 3: insertion, focus-first, bring-forward (spike complete)
- New probe `probe_bring.swift`; `probe_act.swift` gained `--insert` and `--focus`. Agent-created targets in TextEdit, Safari, Notes, Mail; all cleaned up (note in Recently Deleted, draft in iCloud Deleted Messages).
- Bring-forward ~210 ms round trip; range insertion keeps Notes formatting; Safari web inputs work with AXFocused first (and become undoable); native text edits are never undoable via the menu. Corrected finding 12. Findings 15–19 in `docs/spikes/background.md`; ADR 0001 updated.
- Next: Stage 0 — planner turns the brief + spike into spec, plan and features for human approval.

## 2026-12-16 — Stage 0 draft: spec, plan, features (awaiting approval)
- Planner wrote `docs/spec.md`, `docs/plan.md`, `docs/features.json` (135 features, 5 phases: 30/43/27/21/14). JSON validated: unique ids, deps only point backwards, all `passes: false`.
- 21 open questions in `docs/plan.md` § 13; Q5, Q6, Q8 depart from the brief's wording.
- Blocked on: human approval of spec + plan (workflow Stage 0 step 2) before skeleton or any implementation.

## 2026-12-16 — Stage 0 approved
- Human approved spec + plan: product name **handcuffs**, agent name placeholder, all recommendations accepted (incl. Q5 Unix socket, Q6 confirm tiers, Q8 on-device STT in client, Q12 raise floor to macOS 26, Q14 dependencies). Recorded at the top of plan.md § 13; spec/plan status set to approved.
- Next: Stage 0 step 3 — skeleton (repo layout, Makefile, init.sh, lint/type/test CI, docs/decisions/), then commit "initializer: spec, plan, features, skeleton".

## 2026-12-16 — Stage 0 skeleton
- Added: `pyproject.toml` + `uv.lock` (pinned, ADR 0002), `brain/hc` (package + `hc` CLI stub), `tests/` (3 smoke tests), `app/` SwiftPM package (HCProtocol + Swift Testing), `protocol/CHANGELOG.md`, `bench/`, `Makefile`, `init.sh`, `.github/workflows/ci.yml` (macos-26, SHA-pinned actions), `.swift-format`.
- `./init.sh` green locally: ruff, mypy, swift build -warnings-as-errors, swift format lint, pytest 3 passed, swift test 1 passed.
- Needs the human (not blocking Phase 1): install Command Line Tools 27.3 (Software Update) before macOS 26-only APIs (speech, capture). Also: no LICENSE yet — pick one before going public.
- Next: sprint loop, F001 (protocol envelope schema).

## 2026-12-16 — F001 protocol envelope schema
- Sprint contract `docs/sprints/F001.md`: evaluator asked for a revision (fixture layout, canonical JSON, exact rejection reasons, number edge cases, docs); agreed rev 2.
- Built `protocol/schema/envelope.schema.json`, 4 valid + 19 invalid canonical envelope fixtures, `tests/contract/test_envelope.py`. plan.md § 3 gained the envelope-fields paragraph, and the message table now gives `stopped` its own row (it was only mentioned in the `stop` row's purpose text; needed for the enum-equals-plan test). CHANGELOG records the closed-enum tension.
- First evaluation FAILED: whole numbers written as floats (`"v":1.0`) passed every test. Fixed with an integral-float check in the canonical test plus explicit int checks on `v`/`ts_ns`, with negative tests.
- Also fixed my own slip: the notes edit had reformatted all of features.json; restored the original formatting (only F002/F003/F020 notes changed).
- Re-evaluation PASS at 73f3b31. F001 `passes: true`.
- Next: F002 (per-type schemas + strict pydantic models), then F004/F007 in parallel-safe order.

## 2026-12-16 — CI and loop speed (human direction)
- Local `make lint test` after every change is the gate; push after each completed feature; don't wait for CI. Full local suite budget < 2 min (now ~2 s warm).
- CI rewritten: brain on ubuntu-24.04 every push (uv cache), Swift on macos-26 for PRs/nightly/manual (SwiftPM cache). Makefile split into lint-brain/lint-client and test-brain/test-client. Workflow **disabled** for the initial speedrun (`gh workflow enable ci` to restore). ADR 0002 and workflow.md step 5 updated.

## 2026-12-16 — F002 per-type schemas + strict wire models
- Contract rev 1 → REVISE (12 items: trailing-newline patterns incl. F001 envelope, integer maxima, duplicate keys, handshake direction, decision_id for tickets, nullable pid, missing fields, undo range, stronger invalid checks, coverage, maxLength, F003 notes) → rev 2 AGREE.
- Built `protocol/schema/{defs,message}.schema.json` + 20 message schemas, 50 valid / 40 invalid canonical fixtures, `brain/hc/wire/{common,session,observe,act,ui,codec}.py`, `tests/contract/test_messages.py`. F001 envelope patterns now end `(?!\n)$` with 2 new envelope fixtures.
- Found: pydantic `Literal[1]` accepts `True` and `1.0` even in strict mode → version is a bounded strict int.
- For the planner: F076 says "capability reported in hello_ok", but capabilities now travel in the client's `hello` (F002 handshake direction fix). plan.md § 3 table updated.
- Self-mutation checks before evaluation: dropping the confirm countdown validator, the refused rule in the schema, the act agent-scope rule, or allowing newlines in `set` text each turn a test red.
- First evaluation FAILED (no model/schema disagreement found in 62k fuzz cases, but tests missed half of two cross-field rules, the agent-scope rule on 12 of 17 types, and `codec.parse` leaked RecursionError/ValueError). Fixed: 6 new invalid fixtures, a scope test over all 20 types × both agent kinds, `WireDecodeError` for every decode failure, envelope fixtures now carry a valid heartbeat body so model errors land on the envelope field, overlay-based trailing-newline test, standalone strictness test, 400-element cap test, and a committed schema↔model differential test over every leaf of every valid fixture (~6.5 s; turns red when a model bound drifts).

## 2026-12-16 — F007 offline guard + file-size guardrail
- Contract rev 1 → REVISE (inner session must load real wiring with a negative control; AF_UNIX 104-byte path limit; realpath/commonpath/abstract-address rules; guard scope from pytest_configure; scan details) → rev 2 AGREE.
- Built `tests/offline_guard.py` (plugin via `-p offline_guard`, patches from configure to unconfigure, restores exactly what it replaced, `short_tmp` fixture) and `tests/guardrails/{test_offline_guard,test_file_size}.py`; pytester loaded via `-p pytester`. Built in a git worktree while F002 was being evaluated.
- Full suite: 456 brain tests in ~2 s; lint+test ~3 s warm.

## 2026-12-16 — F004 core types, F009 line splitter; F004/F007/F009 closed
- Worked in git worktrees (f004, f007, f009) in parallel with the F002 evaluation; merged into main after PASS.
- F004 and F009 contracts: rev 1 REVISE (F004: args contents, bool-as-int, wire-equal bounds, strict id tests, target pattern; F009: explicit reference instead of splitlines, held-CR cases, cap on any line, poisoned state, real quadratic check) → rev 2 AGREE; implementations PASS.
- F007 PASS; afterwards also blocked the remaining DNS helpers the evaluator found open.
- Suite after merge: 848 brain tests + Swift in ~10 s (schema↔model differential test is ~6.5 s of that).
- Next: F002 re-evaluation; then F005 (claims), F006 (timing log), F008 (import matrix), F010 (parser).
- Re-evaluation PASS on main c595a0a (46/46 mutants killed). F002 `passes: true`; hand-on notes written to F003, F020, F037.

## 2026-12-16 — F005 claims, F010 parser closed
- F005: contract rev 1 REVISE (placement, race test that can't fail, keep claimed pid, error hierarchy) → rev 2 AGREE; PASS (9/9 mutants). Claims registry moved from `agents` to `core` in plan § 2.1 so the gate can read it.
- F010: contract rev 1 REVISE (10 items: huge numbers, ASCII digits, comments, fit to core/wire, surrogates, safe excerpts, caps, empty strings, examples, whitespace) → rev 2 AGREE; first evaluation FAILED on C1 controls → fixed (all Cc, bidi and line separators rejected in strings) → PASS.
- Notes handed to F012 (only `\n` reaches text) and F019 (escape Cf when printing).
- In flight: F006 (rev 2 built in worktree), F008 (rev 2 next).

## 2026-12-16 — F006 timing log, F008 import guardrail closed
- F006: contract rev 1 REVISE → rev 2 AGREE; evaluation FAILED once (rotation close unproven, default_dir untested, on_error could raise) → PASS. Security review: CLEAR with 3 MEDIUMs (FIFO blocking, key-shaped strings, unbounded growth) → all fixed (new `telemetry/files.py`) and re-verified CLEAR.
- F008: contract rev 1 REVISE → rev 2 AGREE; evaluation FAILED twice on bypasses (18, then renamed sys/os) → PASS. Known limits documented.
- Merge slip: the F005/F010 close-out commit had swept in first-draft contracts for F006/F008, causing add/add conflicts; resolved by taking the branch versions (verified identical). Rule for myself: stage only named paths in close-out commits, never `git add -A` in main while drafts are untracked.
- F004 follow-up: rejected id values no longer echoed in errors (security review LOW).
- In flight: F028 (built), F011, F013 (contracts written).

## 2026-12-16 — F028 app resolution closed
- Contract rev 1 → evaluation FAILED (untrusted names unescaped in messages; same-bundle instances indistinguishable) → rev 2 PASS. 10 features passing.
- In flight: F011 (rev 2 built, in evaluation), F013 (rev 2 next), F012 and F014 (contracts drafted).

## 2026-12-16 — F011 dedupe closed
- Contract rev 1 REVISE (close aborted turns, line digests, eviction semantics, gap flush, end-of-stream rules, buffered conflicts, mixed test) → rev 2 AGREE → PASS first time. 11 features passing.

## 2026-12-16 — F013 element table closed
- Contract rev 1 REVISE (10 items) → rev 2 AGREE; first evaluation FAILED (hostile render 400 ms, unvalidated rows) → fixed → PASS. plan.md 4.1 example corrected (no near on labelled rows). 12 features passing.
- Process slip: one F013 commit (5770505) was made with a failing test because the shell chain piped pytest into tail; now using pipefail / direct exit codes.

## 2026-12-16 — F012 intent classification, F014 fencing (in review)
- F012 contract rev 1 REVISE (9 items: key-combo normalisation, focus-dependent keys, pick items, per-verb fields, secure by role, confusables-based normaliser, more credential words, gate calls classify itself, broken resolvers) → rev 2 built (`safety/intent.py`, `safety/text.py`); evaluator + security review running.
- F014 contract rev 1 REVISE (5 items: neutralise fake markers in match form, F013 escape categories, exact format, security review, fence whole render) → rev 2 built (`observe/fence.py`); the shared normaliser moved to `core/match.py` because observe may not import safety. After both merge, `safety/text.py` will re-export it.
- Added `tools/features.py` for safe passes/evidence/notes edits after two close-out slips.

## 2026-12-16 — Proposed new feature (for the planner)
- **Localised intent keywords**: F012's consequential-action stems (send/delete/spend/quit/credential) are English-only, so Latin-script labels in other languages ("Supprimer", "Senden", "Envoyer", "Eliminar", "Löschen") classify as navigate without confirmation. Proposal: per-language stem sets for at least fr, de, es, it, pt, nl, ja, zh, ru, chosen by the app's or system's UI language, plus a test corpus of real localized macOS button titles (Mail, Finder, Safari, Messages). Until then F017 confirms every tap on a pressable role when the UI language isn't English (note added to F017). Dependencies: F012, F017.

## 2026-12-16 — F012 intent classification closed
- Contract rev 1 → rev 2 → rev 3 (allowlist-first after evaluation FAIL + security BLOCKED); three evaluation rounds and three security rounds, ending PASS + CLEAR. Shared normaliser in `hc/core/match.py` with a look-alike table generated from Unicode confusables.txt 16.0.0 (`tools/gen_confusables.py`). Localisation gap tracked (proposal above, F017 note). 13 features passing.

## 2026-12-16 — F014 untrusted-data fencing closed
- Contract rev 1 → rev 2 → rev 3; evaluation FAIL (rev 2) then PASS; security CLEAR with MEDIUMs twice, all fixed. Final design: per-session random tag in the markers, whole-line removal via a generated whole-Unicode fold table (`hc/core/fold.py`, `tools/gen_fold_table.py`), escaped invisibles, flattened brackets. 14 features passing.
- Next: F015 (strict planner prompt; notes carry the end-marker rule), F016 (provider interface + FakeProvider), F017 (gate skeleton), F020 (socket server), F003 (Swift codec).

## 2026-12-16 — F016 + F017 closed
- **F017 safety gate skeleton** (`hc/safety/gate.py`, `stages.py`): async `Gate.decide`, most-restrictive-wins, fail closed (raising/malformed/hanging stages deny `gate.internal_error`), Rehearsal default with `would`, mode/ids snapshotted before stages, `allowed_live()` as the only post-without-ticket test. `AlwaysConfirmStage` classifies itself; unknown or non-English UI language confirms every press (tap/pick/space) and all typing. Security review found a HIGH (space on a focused button bypassed the non-English rule) — fixed. Also an F012 follow-up: typing by keys/cmd+v gets `put`'s field checks (credential words).
- **F016 providers** (`hc/providers/`): `stream_turn` with ttft/inference spans, timeouts, per-chunk pull task (stop bounded 0.1 s past the limit), scrubbed errors with no exception context, linear scrub. Adapters must not swallow CancelledError (check in each real adapter's review).
- Known LOWs, not blocking: scrub misses scheme-less `user:pass@host`; UI language is never set yet, so in Live nearly every press/typing asks until localisation (proposed earlier) and a UI-language source exist.
- Next: F020 socket server (contract in review), then F015, F003, F018.

## 2026-12-16 — F015 closed
- **F015 strict planner prompt** (`hc/prompts/planner.py`): fixed `SYSTEM_PROMPT` (cacheable; no tag, persona or name), fenced PROFILE/TRANSCRIPT/SCREEN/NOTE blocks, caps on raw input. Budget estimate `ceil(chars / 3)` against `PLANNER_BUDGET_TOKENS = 8000` (plan's prompt note: conservative for English; reported, never raised — a full 400-row table goes over, F030 sends anyway, Phase 3 trims). 400-row build ≈ 2.6 ms.
- Known fence behaviour: any line mentioning "untrusted" (incl. the user's task line, window titles, real warnings) is removed whole. Proposed follow-up: span-only replacement, and F030 should tell the user if the task line itself was removed.
- Cosmetic follow-ups: all-blank notes give an empty NOTE block; a generator passed as `notes` gets a misleading TypeError message.

## 2026-12-16 — F020 closed
- **F020 brain socket server** (`hc/server/`): 0700 run dir (fstat on O_NOFOLLOW fd), 0600 socket, same-uid peer check, one client, hello (v before parse, constant-time token, canned errors, fresh ticket key per session — ADR 0003), client→brain direction filter, 1 s handler timeout, close() cancels the session before returning, 64 KiB pre-hello / 4 MiB post-hello lines.
- Watch on Python upgrades: the post-hello limit is raised via the private `StreamReader._limit` (no test covers the raised limit; a rename would silently reject >64 KiB lines after hello).
- Impostor-brain risk (same-uid process squatting brain.sock) is for the client: F021 must verify the peer pid is its parent brain (ADR 0003 addendum).
- Next: F003 (Swift codec), F018 (hard-deny rules), F019 (dry-run dispatcher).

## 2026-12-16 — F018 closed
- **F018 hard-deny rules v1** (`hc/safety/hard_deny.py`, `safety/rules/hard_deny.toml`): secure field, own app, 26 Apple security/permission agents (all of System Settings; ids read from this Mac, nested ids too), apps outside `allowed_apps` (empty = nothing). Unknown focus/target denies; only tab/escape/arrows pass on a secure or unknown focus. Rules parsed once into frozen objects; weakening edits refused at load. `default_stages()` = [hard_deny, always_confirm].
- Carried: F019 must launch exactly `launch_target()`'s bundle id; F030 calls `default_stages()` at startup and fills `allowed_apps`/`self_bundle_ids`; F049/F064 post only to `Action.app.pid` and re-check secureness and focus pid at post time; Phase 4 replaces the `dev.handcuffs` placeholder prefix.
- Behaviour to expect in Rehearsal output: shortcuts like cmd+q are denied (`deny.secure_field`, `secure-unknown`) whenever the client can't report focus.

## 2026-12-16 — F019 closed
- **F019 dispatcher in Rehearsal** (`hc/act/dispatcher.py`, `hc/lang/actions.py`; `safe_text` moved to `hc/core/printable.py`): gate decides every action; `planned:` / `denied: <rule>` / `held:` (Live, until F037) as a human line + one ASCII JSON line; never sends. Typed text redacted whenever secure-field, credential, internal-error or bad-input rules appear anywhere.
- Guardrail `tests/guardrails/act_producer.py`: zero modules reference wire `Act`/`ActBody` (F037 widens to the dispatcher only, with GateTicket); hc.act imports no server, no dump, calls no send/write/drain.
- LOW follow-ups (not blocking): guardrail misses `getattr(codec, "dump")` under hc/act; redaction covers only the `text` arg — any new free-text arg must join it; cap JSON arg key length before MCP/replay/instant commands produce Actions; F037 review must check no producer builds an Act via `parse`/`Message`.

## 2026-12-16 — F027 closed
- **F027 FixtureApp** (`app/Sources/FixtureApp`, `FixtureKit`; `make fixture` → `app/.build/FixtureApp.app`, bundle id `dev.hcfixture.FixtureApp`, ad-hoc signed): plan § 9 controls (AppKit-backed where AX behaviour must be faked), `--lying-set`, `--opaque`, `--slow-ax[=ms]`, `--print-elements`, Rename, ⌘N Add row. Built by a delegated agent, evaluator PASS.
- Must be proven live in F029/verify-outcome (offline tests can't): lying-set AX set leaves Title unchanged *and* without the flag `super.setAccessibilityValue` really changes it; opaque tree empty (menu bar stays visible); menu item id/label take effect; List role (AXOutline vs AXTable).
- Minor: `FormResource.html()` falls back to `Bundle.module`, which fatalErrors if the resource bundle is missing (only for hand-assembled apps).
- Process note: lint results were reported green with a masked exit code (`| head`); always check `make lint; echo $?` without a pipe. Clean `swift test` +~18 s.

## 2026-12-16 — proposals for the planner (from F003 security review)
- Add `maxItems` to `type_list`, `hello.capabilities` and `element.flags` in the protocol schema (minor bump): unbounded arrays let a peer force O(n) work per message; both sides are exposed.
- `act.args.set.text` is meant to be single-line but `^[^\n]*(?!\n)$` lets `\r`, U+0085 and U+2028/2029 through on both sides; tighten to exclude all line breaks if `set` must be one line.

## 2026-12-16 — F038 closed; parallel build mode
- Working mode (user, 2026-12-16): never idle — run every dependency-ready feature in parallel worktrees (CLAUDE.md step 3). In flight: F003 (final eval), F041, F081, F021, F022 (builder agents).
- **F038 always-confirm rules**: ordered rule ids (class → newline → uncertain → non-English), `always_confirm.newline` from a full-text scan, `ALWAYS_CONFIRM_RULES` pinned. Dispatcher now also redacts text when `always_confirm.non_english_field` fires.
- Follow-ups (LOW): `keys cmd+v` of a multi-line clipboard isn't seen by the gate (needs a clipboard reader in GateContext); `_has_line_break` scans unbounded text (fine behind the parser's caps, cap it before non-parser action paths); `pick` must never be executed by typing the item text.
- Watch: one full-suite run failed once under heavy parallel load and passed on rerun (test not captured) — likely a timing test; investigate if it recurs.
- F003 timing (400-row observation, release): decode 10.1 ms, encode 8.4 ms.

## 2026-12-16 — F081 closed
- **F081 SSE parser** (`hc/providers/sse.py`): WHATWG line rules on raw bytes, strict UTF-8 per line (deliberate: raise, not replace), `[DONE]`, comments skipped, 1 MiB line / 4 MiB event caps as bytes arrive, fixed no-echo errors. Built by a delegated agent; evaluator PASS, security CLEAR.
- Process slip: the builder wrote code before tests (tests-first rule); coverage is complete, noted here.
- Known (LOW): CR floods cost ~1.5 MB/s CPU; a valid event in the same chunk as a bad line is dropped (turn fails anyway); adapter obligations recorded on F084–F086.
- Test hygiene: timing-budget tests now use best-of-N runs and the SSE throughput test checks linear scaling — they flaked at load ~100–125 from parallel builds.

## 2026-12-16 — F041 closed
- **F041 scope stage** (`hc/safety/scope.py`): claims checked per action at decide time (`deny.claim` / `deny.unclaimed`, fail closed on `claims=None`), launch target checked against other agents' claims; `ClaimRegistry` keys are casefolded (case variants now conflict) and slotted. Gate order: hard-deny → scope → always-confirm.
- Carried: claim time-of-check vs post (F037/F030 re-check or hold the claim before posting); `claims()`/`release_agent()` keys are lowercase — display `Claim.app.bundle_id`; pid not checked (Phase 5).

## 2026-12-16 — notes from F084 security review (for the planner / later features)
- Crash reporting rule: never capture traceback frame locals for brain exceptions (API keys live in `headers`/`request` locals during cancellation and interpreter exits).
- Provider config must stay user-writable only (never by the planner, MCP or imported settings): `key_env` + `base_url` together decide where a key is sent. Consider pinning known providers to known hosts and showing the punycode host in the model picker (S-14).
- Local providers: whatever process owns the port (11434, 1234, 8000) receives prompts with screen data and controls planner output; say so in the S-14 disclosure; later check the server identity.
- The planner should cap accumulated model output per turn (bounded today only by the total deadline).

## 2026-12-16 — F039 closed
- **F039 name floor** (`hc/safety/name_floor.py`): last gate stage; confirm_must for presses/puts on targets named send/delete/pay/submit (whole word or word ending; run-on suffix list; camelCase/digit splits; confusables, blank fillers; bidi → unknown), independent of the classifier. Return on a non-editable focus and `put` on a non-editable target are floor-checked.
- Known (LOW): all-caps run-ons with unlisted tails ("SENDTOBOB") rely on the classifier; `TargetInfo.value` isn't read by the floor.
- **Tooling bug found (F022 evaluation):** `swift format lint --recursive app/Sources app/Tests` checks no files inside `.claude/worktrees/*`, so worktree lint showed false greens (explains F027's and F003's format slips). Fixed: `make lint-client` passes an explicit file list.

## 2026-12-16 — F003 closed
- **F003 Swift HCProtocol** (built by a delegated agent): strict parser (dup keys, floats, surrogates, BOM, depth 64, 4 MiB lines), schema validator over bundled `Schema/` (drift test vs `protocol/schema`), typed Codable models with `@Nullable`, canonical writer shared with Python; errors carry stage/pointer/keyword only; secrets redacted in descriptions. Timing (400-row observation, release): decode 10.1 ms, encode 8.4 ms (debug ~50–64 / ~45–53 ms).
- `make test-client` regenerates the corpus (~14 s) before `swift test`.
- Caveat: a reintroduced O(n²) uniqueness check would hang the test run rather than fail it; consider a per-test time limit.

## 2026-12-16 — F084 closed
- **F084 OpenAI-compatible adapter** (`providers/openai_compat.py`, shared `providers/http_common.py` for F085/F086): body goldens per token field, images, HC_* env keys (never to local URLs unless opted in), https-only except exact local hosts, no redirects/proxies/.netrc, bounded reads (unbuffered aiter_bytes sliced to 64 KiB; non-identity Content-Encoding refused unread), total deadline, fixed no-echo errors raised fresh at the boundary. `ttft` now fires on the first non-empty chunk. `lmstudio`/`vllm` added to PROVIDERS. Built test-first by a delegated agent.

## 2026-12-16 — F022 closed
- **F022 HCAccess walk** (built by a delegated agent): AXBackend seam, FakeAXBackend (JSON trees), RealAXBackend (read-only calls only), walk rows with `secure`; role+subrole read first; secure subtrees and any failed role read seal the subtree (Rev 3); frames clamped; bounded visits/depth/cycles. Carried to F023 (per-node child caps, huge strings), F024 (labels on secure rows; move the fake to a test target).

## 2026-12-16 — F045 and F085 closed
- **F045 risk stage v1** (`safety/risk.py`, `risk_memory.py`, `rules/risk.toml`): heads-up for reversible changes in mail/productivity apps (whole-word); confirm_must for select-all (cmd+a, shift+navigation, Select All item) followed by erase/put/menu Cut/Paste in the same (agent, turn) — separate no-turn slot; high-risk apps; `risk.unsure`; soft-fail `risk.error`. Bounded memory (64 agents LRU), lock, one Gate per session (F030 note). Proposed for later: iTerm2, Console, Disk Utility as high-risk; split risk.py's loader before F046.
- **F085 Anthropic adapter** + shared `providers/http_stream.py` (all F084 rules now enforced in one place for every adapter). Decisions: `anthropic-version` default 2023-06-01 (2026-10-21 configurable); 5 MB base64 image cap; unknown events and delta types ignored (ADR 0005). The F084 missing-key message is now "API key missing (set HC_X)" — the old "missing API key: set …" (quoted in F084's contract and evidence) was mangled by stream_turn's scrubber.
- Known LOWs: a second `message_delta` can't clear an earlier truncation; `[DONE]` inside an unknown event ends the turn (fails closed).

## 2026-12-17 — F086 closed
- **F086 Gemini adapter** on the shared core: header-only key, exact URL, STOP/MAX_TOKENS/other finish handling with an allowlist, thought parts skipped, EOF after finishReason as the only clean end (shared core now fails any stream cut mid-event, for all adapters), 20 MB request cap, strict model segment and base URL checks. All three adapters (OpenAI-compatible, Anthropic, Gemini) are now in; routing (F088) and warm connections (F090) remain.

## 2026-12-17 — F026 closed
- **F026 HCReach**: read-only reachability check before each walk. `ok` needs AX windows plus an on-screen layer-0 window larger than 1×1 of a verified pid/bundle. Anything undecidable → `off_space`. Accessibility not granted is its own error. The assembler enforces the schema's cross-field rules and takes the pid only from the verified result (with bundleID + launchDate for later pid-reuse checks). Per-window AX timeouts and a budget.
- **Deferred:** the latency target and live signal checks go to F029 (notes). The ~1.35 s worst case for a hung app goes to F023 (note).

## 2026-12-17 — F024 closed
- **F024 secure fields (client):** one guard decides whether a value may be read, and the walker has a single gated read site, enforced by a source scan. Secure matching folds case, width, diacritics and invisible characters and fails closed. A role-less node seals its subtree. That changed one F022 regression on purpose: unlabelled children of role-less nodes no longer appear.
- **On the wire:** secure rows keep their label but never carry a value, near text or `editable`. ADR 0006 records this. Cross-script homoglyphs remain a documented residual. Showing secure labels to the planner later needs its own security review.

## 2026-12-17 — F021 closed
- **F021 HCBridge + hc-client** (Swift): a POSIX Unix-socket client (ADR 0004). Peer pid and parent pid are verified before any write; the token arrives over an inherited pipe, never the environment (ADR 0003 addendum 2; plan § 3 updated). The handshake, framing, backpressure, backlog and heartbeat paths are all mutation-tested.
- **Lesson:** the evaluator caught nondeterministic test harnesses (closed-fd number reuse across parallel tests, a stale accept thread, no SO_NOSIGPIPE on test fds). Socket and fd tests must never use closed descriptor numbers, and test-side fds always get F_SETNOSIGPIPE.
- **For F029:** write the token plus `\n` and close the write end; more than 256 messages in one read trips `.backlog`, which fails safe.

## 2026-12-17 — F088 closed
- **F088 per-job model routing:** a strict config file decides which provider handles each job (planner / decisions / speech).
  - The file is read once through descriptors, refused if it's group- or world-writable, has an ACL, or is owned by someone else.
  - A cloud key never goes to a local or custom host unless that is labelled, and labels show "custom host" and punycode hosts.
  - Errors never echo config values.
- **Guardrail exception:** `ctypes` is allowed only in `providers/fs_acl.py`, which reads ACLs. It's tested so it can't spread.
- **Makefile:** pytest now gets a per-run `--basetemp`, which fixes flakes from parallel sessions pruning each other's temp dirs.
- **For F090:** build every client with `http_common.new_client`, and refuse a failing `acl_get_entry` (note).

## Proposals for the planner (2026-12-17)
- **F012 classifier SPEND stems** (from the F040 security review): add bid, book/booking, reserv, rent/rental, tip, upgrad, trial, get, install, 1 click/one click, renew, preorder, pledg. Also treat a currency symbol (Unicode Sc), a currency code next to a number, or a two-decimal price as SPEND. Today these only trigger when the Spends label is off, so with labels on, such presses are not confirmed as spends.
- **Plan § 4.4** (from F046): add the `decision` timing span with outcomes no_risk/ask/deny/timeout/malformed/error (implemented in telemetry; ADR 0007).

## 2026-12-17 — Load-robust timing tests
- **Problem:** at load averages of 30–130 from parallel builds, the fence 5 ms per-table budgets and the parser's 50 ms long-line budget failed. Best-of-N didn't help.
- **Fix:** these now assert linear scaling (4× input under 8× time) plus a loose backstop (fence 50 ms, parser 0.5 s). The 5 ms fence target becomes a `make bench` item for when the harness lands (F099/F100).
- **Rule:** unit tests check complexity; benchmarks check absolute latency.

## 2026-12-17 — F040 closed
- **F040 permission labels:** Reads / Types / Sends / Spends per agent, as a gate stage. A label that is off **denies**; it doesn't ask. Labels are all off until a profile turns them on, and labels belonging to another agent grant nothing.
  - The security review blocked on money buttons (only "pay" was caught). The fix adds currency, price and commit-to-pay detection, reading the control's value too.
  - Unrecognised or non-English press words fail closed when Sends or Spends is off.
  - Single observe-request producer: `act.observe.build_observe`, guarded by a test.
- **Known gaps:** generic buttons ("Continue", "OK") with no price shown, and spelling-suggestion menu items. Small test follow-ups are in the F040 notes.
- **Process:** an evaluator mutated a builder's live worktree. Rule now: reviewers mutate only in isolated detached copies (memory saved).

## 2026-12-17 — F031 closed
- **F031 HCStop:** the kill switch's detection side. It uses a listen-only session key tap, so Esc still reaches apps and the tap can never post or swallow events (scanned). Double-Esc within 1.0 s (inclusive, auto-repeat ignored) sets the stop latch synchronously. `onStop` runs on its own queue. `checkAct()` returns `.stopped`. A dead or disabled tap is reported, never silently healthy, and loss never clears the latch.
- **Known limit:** Secure Event Input blinds the tap. Menu-bar Stop and Ctrl-C are the backstops; F035 will check `IsSecureEventInputEnabled()`.
- **Wiring left to F029/F035/F049:** sending `stop`, Live arming from health, and checking `checkAct()` before every act (notes recorded).
- **Tests:** HCStopTests run serialized (semaphore-blocking tests could starve the shared Swift Testing pool under load). `test_lines` linear check now interleaves runs.
- **Plan § 4.4 proposal (from F098):** add a `prompt` timing span with optional int fields `prompt_chars`, `est_tokens` and `trimmed_rows` (ms = render/trim time). It's implemented in telemetry.

## 2026-12-17 — F046 closed
- **F046 decision check:** a model-backed risk decision feeds the gate through `GateContext.decision`.
  - It fails closed: malformed, timed-out, errored or contradictory answers all become "ask".
  - It can only raise an outcome, never lower one. A model deny survives the risk stage's error paths.
  - Verdicts are bound to the action, and a stop during the decision always propagates.
  - ADR 0007: timeout → ask. The decision call is skipped only for exempt verbs or when the outcome is already deny.

## 2026-12-17 — F023 closed
- **F023 visible-first walk:** tables, outlines and lists contribute only visible rows/children, with a frame fallback. Every AX element reference gets the 150 ms messaging timeout before its first read; the security review found that deduping by CFEqual skipped new references, which was fixed. There is one budget check per IPC call, so the worst case is 250 ms + 150 ms. Row, child and visit caps are flagged `truncated`.
- **Reading limits:** strings are bounded before bridging. A role or subrole over 64 units is treated as secure, which closes a cut-string bypass of the F024 secure gate.
- **HCReach:** the window-state budget is now checked per attribute.

## 2026-12-17 — F098 closed
- **F098 prompt budget:** the system prompt is a fixed constant, first in every provider body, for caching. The element table is trimmed to fit by priority, from flags never text: focused, then selected/secure/editable, labelled, unlabelled, offscreen. Refs are kept, there's one "N of M shown" header, and the screen fence stays intact. A `prompt` timing span carries counts only.
- **F030 hard prerequisite:** refuse any ref not in `PlannerPrompt.shown_refs`.
- **Merge note:** the F046 + F098 telemetry conflict was resolved. `SpanRecorder` gains the optional prompt count fields, and the span count is now asserted as `len(SPANS)`.

## 2026-12-17 — F043 closed
- **F043 CLI confirmations:** `ConfirmQueue` (FIFO across agents) plus `TerminalPrompter`.
  - Only an exact `y`/`Y` typed into the user's own terminal (`/dev/tty`, same device as stdin) after a 0.4 s dwell and a re-flush approves. Type-ahead and stale lines are discarded; non-TTY, background, timeout and stop all cancel.
  - Every untrusted field is escaped by Unicode category and conservatively hard-wrapped with a fixed prefix, so screen text can't fake a prompt.
- **Left to later features:** ticket issuance on Yes (F037, from the queue's own record only), turn discard on decline (F067/F068), and hard-denying the terminal hosting `hc` plus holding dispatch while a prompt is open (F030/F068/F122–127).

## 2026-12-17 — F087 closed
- **F087 error scrubbing:** one pattern set in `core/redact.py` covers vendor key shapes, auth headers, URL credentials, long tokens and the exact values of any set `HC_*` env var.
  - Coverage: errors (str, repr and args), every log handler (filter on handlers, root included), crash hooks and warnings.
  - The secret-scan guardrail runs over the provider tests' logs, captured output and raised errors.
- **Test lesson:** process-wide logging setup in a test must be fully restored. A leftover filter on pytest's own handlers made other tests' "no secrets logged" checks pass falsely, and the evaluator proved it with a planted leak. `tests/conftest.py` now snapshots and restores handler filters and levels.
- **Known limits** (redact.py docstring): keys under 8 chars, some encoded or split forms, long punctuated URL passwords. Follow-ups for F030: an unraisable hook, and `install()` for any later handler.

## 2026-12-17 — F025 closed
- **F025 fingerprints:** `fp_` plus 8 bytes of SHA-256 over seven length-prefixed fields (ADR 0008): window title, role, label, window-relative frame bucket, content and AX path. Values are excluded for editable or secure rows, so typing never changes a fingerprint and secrets never enter it. Twin windows are told apart by title. Refs run e1..eN within one gen, and `GenCounter` increments once per observation.
- **Residual:** windows with identical titles and identical layouts share fingerprints. F049/F058 must refuse targets whose fingerprint isn't unique.

## 2026-12-17 — F029 merged, live check pending
- **F029 `hc observe --app`** is merged: evaluator PASS and security CLEAR, with the offline e2e covering the real spawner, token pipe, failures and golden output. It is **not yet `passes: true`**, because the manual live check needs FixtureApp on the user's current Space.
- **Partial live run:** the not-running, off-Space, unknown-name and cleanup paths behave correctly, and the timing spans are recorded. Remaining steps are in the F029 notes.
- **Environment findings** (iCloud-synced `~/Documents`):
  - codesign refused the FixtureApp bundle over File Provider xattrs. `make-fixture-app.sh` now runs `xattr -cr` before signing.
  - The venv's `.pth` files keep getting the macOS `hidden` flag, and Python 3.14 skips hidden `.pth` files, so `uv run hc` fails with `No module named 'hc'`. Workaround: `PYTHONPATH=brain .venv/bin/python -m hc.cli …`, or `chflags nohidden .venv/lib/python3.14/site-packages/*.pth`.
  - Real fix (user's choice): move the repo out of iCloud-synced `~/Documents`.

## 2026-12-17 — F037 closed
- **F037 gate tickets:** safety mints `HMAC-SHA256(session key, canonical {v, type, agent, body-without-ticket})` only for decisions it recorded itself. They are one-shot and stamped with the session epoch, and confirmed decisions come only via the queue's recorded approval and runtime registry. The Swift `HCTicket` verifies them in constant time and never normalises text. Keys live only in safety and are dropped on disconnect. ADR 0009 and its addendum have the details.
- **Merge:** `brain/hc/cli.py` became the package `hc/cli/` (`__init__.py`, `serve.py`) to stay under 400 lines. `hc observe` now uses the real ticket keys.
- **Notes for F049:** one ticket per confirmed decision (bring_forward before act); refuse a repeated action_id. **For F030:** resolver `table_gen()`/`fingerprint(ref)`.

## Proposals and notes (from F030 build)
- **Proposal (F015 follow-up):** the fence currently removes whole lines mentioning "untrusted" (task lines, window titles, real warnings). Replace only the matching span instead.
- **F087 optional item skipped:** advancing the HC_* exact-value search by `len(value)` was not done. The pathological overlap cost only arises from the user's own env values.

## 2026-12-17 — F030 merged, live smoke run pending
- **F030 `hc run` (Rehearsal):** one Session per run, with one Gate, claims and the `CLI_RUN_PROFILE` (Reads+Types on, Sends+Spends off).
  - `Session.submit` is the single choke point. Unshown or unknown refs → `deny.unknown_ref` before the gate.
  - Turn integrity: a truncated turn, ProviderError or dedupe abort discards the whole turn.
  - Focus becomes unknown after any app-touching action except scroll, look and find, so at most one keystroke per observation is judged with known focus.
  - Self-target and unknown-host refusal (exit 8); `--live` refused (exit 13); full exit-code table.
  - The CLI is split into `hc/cli/{__init__,spawn,link,observe_cmd,run_cmd,host,serve}.py`.
- Not `passes: true` until F029's live check and F030's smoke run happen with the user present. Steps are in the F030 notes.

## 2026-12-17 — F090 merged (passes pending F099)
- **F090 warm connections:**
  - One HTTP/1.1 keep-alive client per provider route, built only by the pool. No env, no redirects, no hooks, no auth or cookie defaults, and the Router accepts only pool-issued clients.
  - The warm-up is a keyless HEAD on input start, and the turn awaits it.
  - Explicit limits (4/2/30 s), a 2 s pool timeout, per-request route timeouts.
  - Streams are drained to the end of the HTTP message after a clean SSE end, so the connection can be reused. F085 rule 8 is restated as "nothing after the end marker is parsed" (ADR 0010).
- `passes` waits for the F099 bench harness.
- **Tooling note:** run same-size mutants with `PYTHONDONTWRITEBYTECODE=1`, because stale `.pyc` files can mask them.

## Proposal for the planner (from F047 security review, MEDIUM)
- **New always-confirm class "grant/authorize/run":** buttons such as Allow, OK (on permission or consent sheets), Continue (on consent flows), Open (downloaded files), Run, Download and Authorize/Grant are currently plain-allowed under the run profile and Sends-on Live. An injected page could get the agent to approve an OAuth or site-permission prompt, or run a download.
  - Spec S-4 doesn't list this class, so this is a spec gap.
  - The class should be decided before F036 Live. Also add these labels to the red-team RT12.

## 2026-12-17 — F042 closed
- **F042 Private mode** (`hc run --private`): exactly one app may be observed or acted on.
  - Brain: the gate stage `deny.private_mode` and Session pre-checks; exact bundle-id compare everywhere; unknown or mismatched pid fails closed; between turns everything is refused; no provider warm-up while private.
  - Client: `PrivateLatch` refuses any other app before any workspace or AX call.
- **Act-side client refusal** is for F049. System-wide key combos are noted on F049, and reply matching by request id on F068.

## 2026-12-17 — F047 closed
- **F047 red-team suite** (`tests/redteam`): 23 injection cases driven through the real F030 path with an obeying planner. Nothing proceeds without a Yes, no hard-deny is bypassed, and the fence holds.
  - Mutants on the name floor, gate merge, confirm judge, fence and fence_text are each caught.
- **Production fixes found by the suite:**
  - a zero-width-split marker survived the fence;
  - regional-indicator and enclosed letters are now folded;
  - new gate stage `deny.fence_text` blocks typing the session tag or "untrusted". It is best-effort per action and over-matches; the user-facing explanation is noted for F036/F068.
- **Open MEDIUMs moved to F036 as Live prerequisites:** the confirm card must show trusted action and why fields; consent/execute buttons need an always-confirm class (planner proposal).

## 2026-12-17 — F032 closed
- **F032 held-key ledger** (new `HCInput` target): every down is recorded before it's posted. Downs are refused after the stop latch or the seal; on stop the release runs LIFO per pid with correct modifier flags, off the tap thread.
  - Failures are kept and retried. A stuck modifier blocks later downs.
  - After the seal, only held entries can be released, at their recorded point.
  - Limits: a 64-entry cap (`.full`), keys 0...127 only.
- **Posting is confined to `RealEventSink` via `postToPid`,** enforced by a recursive, string-aware scanner. It bans side doors (`dlsym`, `@_silgen_name`, AppleScript, IOHID, `CGPost*`) and implicit or aliased `post` calls.
- **Wiring for later features:** F034/F035 wire `StopRelease.handler`; F036 adds a delayed retry and release on disarm; F064 posts only through the ledger and checks process start time.

## 2026-12-17 — F044 closed
- **F044 heads-up confirmations:** a 3 s countdown where silence proceeds, allowed only for an allowlist of reversible-change rules. Four independent layers keep every must-approve decision off the countdown.
  - Fail-closed input: only `y`+Enter means Now; any other input, abnormal terminal mode, paused output, background or clock jump cancels.
  - Both confirm cards gain a trusted `why:` line built from rule ids.
- **Documented residual:** text typed without Enter is ignored.
- **Not wired into the turn loop** until the Phase 4 overlay exists (F068/F112 notes).

## 2026-12-17 — RT22 flake fixed (test assumption, no product change)
- **Root cause:** `test_rt22_typing_the_session_tag_is_denied` pinned the exact rule ids of the `pick` of the typed tag, but the labels stage (spends off) legitimately reads the random tag's own characters. `cad`/`aed` next to a digit is a currency amount and an all-digit tag is a bare amount (`label.spends`); an all-letter tag is an unfamiliar word (`label.unknown`); a letter-spaced tag whose only letter is `a` reads as an English UI word, so no `label.unknown`. Roughly 1 in 300 tags; not test-order state. `deny.fence_text` always fired first and the outcome was always deny.
- **Fix:** the random-tag test now requires `deny.fence_text` first plus at most one known label reason; a new parametrized test forces one tag per class with its exact rule ids. Stress: 2000 forced random tags, 40 redteam loops, 3 `make test` runs, all green.

## 2026-12-17 — Decisions and proposals (main session)
- **F033 startup replay** (ADR 0011, on branch f033). The human delegated decisions ("take the decisions that are best suited"). The main session decided that a client may, at start, post key/button releases left held by an earlier crashed Live session, even outside Live. The reason: it completes that session's release and is not new input. Constraints:
  - releases only;
  - only from a file written by a Live session;
  - only to the same pid, bundle id and launch date;
  - a visible stderr line and an event record;
  - `--no-release-replay` kill switch.
  
  The human was told and may reverse this. The fallback is to replay only once the next session is Live.
- **Planner proposals:**
  - a "replay" action path feature (from the F048 contract), so F048's registry has a reserved file for it;
  - a release-only client that the brain starts once after an abnormal client exit (`HC_RELEASE_ONLY=1`; from F033);
  - a plan §3/§5.3 note that client heartbeats use a continuous clock, so Mac sleep ends the session (the safe side; from the F033 review).
- **Planner proposal (from the F108 review):** when F109/F123 wire disk profiles into runs, show the profile's labels. Require explicit user confirmation before a file-sourced profile with Sends or Spends on is used.
- **Planner note (from the F074 contract):** F075 adds the image to the wire. It is a minor protocol bump:
  - `observe.want_image` and `observation.image`, sent only when the peer's minor version and the `"image"` capability allow;
  - schema copies, models, fixtures and the CHANGELOG kept in sync.
  
  The "never capture these apps" list beyond the single Private-mode app needs its own feature if wanted. F077 maps PrivateLatch to HCCapture's CapturePrivacy and adds the overlay pid.

## 2026-12-17 — F048 closed
- **F048 action-path guardrail.** Test-only; 147 tests, about 5 s. Every act path is registered: planner, confirm_yes and confirm_now are live, and future paths have reserved placeholders.
- **Static scans** pin the full chain from gate decision to ticket to Act. They also cover:
  - private attributes;
  - reflection;
  - wire writes and socket sends;
  - codec internals;
  - what the gate is fed;
  - agent ids.
- **A runtime checker** proves every act has its own recorded gate decision and an HMAC-verified, one-shot ticket.
- **Documented limits:** it is a tripwire, not a sandbox. Computed names and edits inside gate.py are for review. The real defence is the ticket chain plus F049's client verification.
- **For F049:** `BrainServer.send` must accept an Act only if it is identical to a `Dispatched.act` from this session, and only once.

## 2026-12-17 — F074 merged (passes pending the human occlusion check)
- **HCCapture** captures one window via ScreenCaptureKit: preflight, then SCShareableContent, then the desktop-independent filter, then captureImage. Frames go to ≤1280 px and an in-memory JPEG on a quality ladder with a 400 KiB cap (too_large otherwise).
- **Fail-closed refusals, in order:** private mode, own process, no Screen Recording, window not the claimed app's, off-screen.
- **Guardrails:** ScreenCaptureKit appears only in RealCaptureBackend. Banned: prompting APIs, runtime class or symbol lookup, and titles.
- **Not reachable from production** until F075/F077.
- **For the human:** run `hc-capture-check snap --runs 5` and `occlusion` with Screen Recording granted. See the F074 notes.

## 2026-12-17 — F034 closed
- **F034 brain stop.** One synchronous StopSwitch per run. In order it latches every session and revokes tickets, then cancels the confirm queues and turn tasks, which closes the provider streams. It logs only after that.
  - **Refused after a stop:** every act path, checked after each await, refuses with `deny.stopped` (exit 15).
  - **Stop reply time:** p95 0.33 ms on its own, 0.38 ms over the socket while a turn streams; the target is 30 ms.
  - **Hardening:**
    - switch wiring is required, and a guardrail checks it;
    - stop sources from the wire are sanitised;
    - a schema-invalid `stop` line still triggers a stop;
    - repeated stops are capped;
    - Ctrl-C works even if logging fails.
- **Rebased onto F048:** Session no longer reaches the ticket issuer; it goes through `Dispatcher.revoke_tickets()`. Six AGENT_SITES and NOT_PATHS entries were added, each scoped exactly.
- **Known gap:** a `stop` arriving between the hello and the start of the body still stops the run, but gets no `stopped` reply.

## 2026-12-17 — F108 closed
- **F108 agent profiles (`hc.agents`).** Profiles are stored as JSON with a versioned schema (v1 migrates to v2) and strict validation. Label defaults are R/T on and S/Sp off, and labels never remove a confirmation.
- **Secrets:** profiles have no key field. `has_secret` refuses keys, including env values and the id tail. Known limits are in ADR 0012.
- **Personality** can never reach the planner. Two guardrails enforce this, along with `repr=False` and an invariance test.
- **New `core/owned_file`:** checked reads and O_EXCL atomic writes. `routing.toml` now uses it. The evaluator's test found and fixed a bug: a failed temp-file create used to delete the planted file.
- **`hc run` still uses only the built-in profile.** F109/F123 must show the labels and confirm a file-sourced profile with Sends/Spends on.
- **Planner proposals from the F065 contract:**
  - an explicit `untarget` message from the brain (F123), so the client doesn't have to infer when targeting ends;
  - a brain-side "capability pending" hint, or a re-observe once after 2.5 s for an Electron app reporting `ax_partial` while the flag settles;
  - a gardening item: F033's `HeldInputStore` read/write methods delegate to the raw extension that F065 adds.
- **Decision (main session; the human may reverse):** F065's AXManualAccessibility flag is an observation-enabling, reversible write. It is allowed in Rehearsal and is not gated by F049. Every refusal is checked first: stop, private mode, own app, untrusted, cap, pid reuse, journal. ADR 0017.

## 2026-12-17 — Toolchain 27.3 fallout (branch toolchain-27)
- CLT for Xcode 27.3 (Swift 6.4.4, macOS 27.3 SDK, no Xcode) turned `make lint`/`make test` red. Fixed with no behaviour change; details and versions in ADR 0002.
  - SILGen crash on a typed-throws closure in `??` (ObserveService): now if/else.
  - SwiftUI `@State` macro has no plugin in the CLT: FixtureApp keeps its `@Observable` model in a plain `let`.
  - Two HCBridge test fd races from F033's process spawns: close-on-exec for the spawned client, and a test-side `spawnGate` lock.
- The SpeechAnalyzer "Known gap" is closed.

## 2026-12-17 — F033 closed; toolchain 27.3 merged
- **F033 client liveness and release.** One SessionGuard exit path covers disconnect, two missed heartbeats, handler errors, six signals, other exits and an unsolicited `stopped`. Each exit releases held input and then exits once.
  - **Crash journal and next-start replay:** ups only, bounded and identity-checked, with a kill switch (ADR 0011).
  - **Brain heartbeats:** a 1 s silence closes the session and triggers F034's `peer_lost` stop.
- **Toolchain:** CLT 27.3 (Swift 6.4.4, macOS 27.3 SDK).
  - Fixes: a SILGen-crash workaround in ObserveService, and FixtureApp without `@State` (SwiftUIMacros isn't in CLT).
  - Test-only fd-inheritance fixes in the HCBridge tests.
  - ADR 0002 marks the SpeechAnalyzer gap closed.
- **Planner proposal (from the F095 contract): audio wire path for brain-side STT.** When the `[stt]` route isn't `on_device`, the client sends the utterance's 16 kHz mono 16-bit audio to the brain in new, size-capped client-to-brain `audio` messages. The audio is never logged. In Private mode the client refuses unless the route stays on this Mac. The brain answers via `hc.audio.stt.transcribe_utterance`. Depends on F093, F095 and F102.
- **Planner proposals (from the F092 contract):** feed decision-model calls to the F116 cost meter, and add the new decision span names to plan §4.4.

## 2026-12-17 — F089 closed
- **F089 capability checks.**
  - **Vision verdicts:** a config `vision` setting first, then a fresh cache entry, then the provider's own metadata. If none answers, the model counts as unsupported. A request with images is refused (exit 16) unless its verdict matches the same job, provider, model and route hash.
  - **`hc check`:** a constant latency probe that names the hosts it contacts first. It warns against the 3.5 s / 0.4 s targets. `hc run` never probes at start.
  - **Guardrails:** `stream_choke` (every `.stream` read or call is allowlisted per function) and `no_probe`.
  - **Bug fixed:** F084's `endpoint` used to decode the path, so a `%3F` base URL crashed the Router.
- **Hand-off:** F074/F075 must call `ensure_vision(job)` before capturing a frame and pass the verdict to `stream_turn`.

## 2026-12-17 — F116 closed
- **F116 running cost estimate.** Prices come from a dated price table, with verbatim page quotes in ADR 0014.
  - **Token counts:** provider-reported where available (capped and validated); otherwise an approximation, labelled as such.
  - **Totals:** exact Decimal amounts per agent and per session.
  - **Unknown is never shown as $0.** That covers local and OpenRouter models, custom hosts, requests that may not have been billed, and image requests that were refused.
  - **Output:** a cost line in the summary and a typed `cost` span.

## 2026-12-17 — F093 closed
- **F093 on-device speech recognition (HCAudio).** Uses SpeechAnalyzer only, with installed assets only; nothing ever leaves the Mac. The mic permission is read as status only.
  - **Stop:** the stop latch and stopNow switch the mic off on every path. A HIGH found in security review (an interrupt during start left the mic running) is fixed, and transition-table and random-walk tests now cover it.
  - **Wire:** partials and finals go over the existing `transcript` message.
- **Pending, human:** `hc-stt-check listen` once the speech assets are installed. Wiring into the app and hello comes with F102; see the F102 notes.

## 2026-12-17 — F065 merged (passes pending the human fixture check)
- **F065 Electron capability probe.**
  - **Detection:** an app counts as Electron if it ships the Electron Framework folder; detection is read-only.
  - **Write:** `AXManualAccessibility` is set only on the claimed app element, and only from RealAXFlagBackend.
  - **Settle:** non-blocking, checked at 2.5 s and 6.0 s.
  - **Release:** a balanced `false` on the next target, after 30 s idle, or on stop or exit, through F033's SessionGuard `afterRelease` hook within a 0.5 s budget.
  - **Crash journal:** hardened, with next-start replay.
  - **Refusals:** stop, private mode, our own app, untrusted, the cap, pid reuse, and the off switch.
- **Rehearsal write decision:** ADR 0017. The human may reverse it.
- **For the human:** a manual check on the ElectronLike fixture, opened on stage.
- **Decision (main session; the human may reverse): F035 Secure Input ends Live.** While Secure Event Input is on (a password field is focused, or Secure Keyboard Entry is enabled), the double-Esc tap is blind. The stop tap therefore counts as unhealthy, and any Live session ends with `stop{permission_lost}`. Revisit when the menu-bar Stop ships (ADR 0020).
- **Planner proposal (from the F035 contract) for F036:** `arm`/`disarm` direction is inconsistent. Plan §3 says brain→client, while `CLIENT_TO_BRAIN`/`Bridge.clientToBrain` list them as client→brain. There is also no client message for "arm refused". Fix the protocol direction and add an arm-refusal reply.

## 2026-12-17 — F092 closed
- **F092 decision checks.**
  - **How each check runs:** the heuristic goes first. If it isn't sure, a model gets 400 ms, and if that fails the check falls back to its fail-closed default.
  - **"Risky" sits inside the gate** as an async stage. It can only make results stricter. It never runs after an earlier deny. It denies if the view changes while it waits.
  - **Disclosure:** the start-up disclosure lists exactly what is sent.
  - **The other three checks** are library-only, with hand-off notes for the features that will use them.
- **Optional, open:** a test for the table_gen-only change in the view check (LOW).

## 2026-12-17 — F095 closed
- **F095 brain STT adapter** for openai and whisper.cpp.
  - **The only way in** is a sealed route plus `transcribe_utterance`. That path refuses on-device and mismatched routes, and in Private mode it refuses any route that leaves the Mac, all before any request is sent.
  - **Requests and responses:** same host only, strict parsing, hard caps, and the audio is never written anywhere.
  - **Disclosure:** speech and model destinations are disclosed separately.
- **Not wired yet:** audio from the client to the brain is still a proposal (see earlier).
- **Watch:** `tests/e2e/test_spawn_stub.py::test_token_only_on_the_pipe_and_nothing_else_inherited` flaked once under load.
- **F094 parked** (built, branch f094 @ 3f86a36). Security review: CLEAR with one MEDIUM (onStatus under commitLock), which must be fixed before merge. The LOWs are listed in the F094 notes and the backlog.
- **Human batch A addition (from the F052 contract):** a short activation probe, `hc-bring-check --live` against FixtureApp. It checks whether the background client can bring an app forward under macOS 26 cooperative activation. It visibly takes focus, so it needs a human present. If every attempt is denied, F052 stays open and ADR 0024 is amended (escalation).

## 2026-12-17: F035 merged (passes pending human hc-stop-check); docs/backlog.md started; batch A checklist ready
- **F035 stop-tap health.**
  - Live is refused when the double-Esc tap is absent, disabled, can't be re-enabled, Secure Input is on, or Input Monitoring is revoked (re-checked on every poll).
  - The gesture stop goes through `SessionGuard.latched`, so held keys and AX flags are released at once.
  - The brain's `TapWatch` follows the hello capabilities and the heartbeat `tap` state.
- **docs/backlog.md** now holds LOW findings, per the launch process rules.
- **docs/batches/batch-a.md** is the single human checklist for batch A. It covers F029, F030, F074, F065, F093, the F052 activation probe, F035 Part 6, and the decisions.

## 2026-12-17: F139 and F090 closed
- **F139 `make bench`:** offline and keyless, Rehearsal only. Fake-clock first-reply rows: warm 20 ms vs cold 50 ms. Wall-clock rows are labelled synthetic. Replay and step placeholders stay until F150/F068.
- **F090 warm connections:** its bench step is now evidenced by F139. `warm_l1.py` and `warm.json` are retired.

## 2026-12-17: Batch A, automated part
- See docs/batches/batch-a-record.md.
- **F052 probe: plain `activate(options:)` works; `activate(from:)` is refused.** The AX focused app is the only reliable frontmost source; NSWorkspace stays stale.
- **Bugs found:**
  - concurrent-run FileExistsError: exit 1 instead of 7 (blocks F029);
  - a spurious stop span and noise lines at every normal run end (F033 client SIGTERM, then a stop message);
  - F065 classification deviations: rich only at 6 s; inert stays partial, not opaque.
- **Re-measure Reach.check latency** (87 ms in a debug build under load, against the 20 ms target).

## 2026-12-17: F151 closed
- **F151:** decision-check model calls are now in the running cost estimate.
  - The cost line gets a per-job breakdown.
  - Pricing happens after the gate and can never change a decision.
  - Unknown costs are never shown as $0.

## 2026-12-17: F136 and F137 closed
- **F136** (arm/disarm directions; arm_result through the fail-closed ArmExchange; protocol v1.1 lockstep) is merged.
- **F137** (always-confirm for grant buttons; element `container`) is merged.
- Owed by F036 (recorded in its notes): the on_stop/drain wiring, a disarm on any error after `arm`, a stop re-check after `request`, and a fresh bring-forward engine on re-arm.
## 2026-12-17: Batch A bugs fixed (branch fix-batch-a, not merged)
- **Concurrent brains (blocks F029).** Root cause: the single-instance check was check-then-bind with no atomicity. `clear_stale` probed the socket, then `asyncio.start_unix_server(path=...)` removed any socket at the path and bound, so two brains could both pass the check. The loser crashed on bind (FileExistsError, exit 1), could unlink the winner's live socket, or removed the run dir under the winner (Link's own rmdir).
  - Fix: the server takes an exclusive `flock` on the run directory (`paths.lock_run_dir`) before the stale check and holds it until close. It binds the socket itself (`bind_socket`, never unlinking; EADDRINUSE/EEXIST → RunDirError → exit 7) and removes the empty run dir under the lock. Link no longer rmdirs.
  - Tests: `tests/unit/server/test_run_lock.py` and `tests/e2e/test_concurrent_brains.py` (a seam forces the second brain, a real subprocess, into the check/bind window: one exit 0, one exit 7 with the fixed line and no traceback, run dir gone).
- **Spurious stop span at every normal end (F033/F034).** Root cause: cleanup SIGTERMed the still-connected client first. SessionGuard treats SIGTERM as a signal stop and sent `stop{signal}` into a run that had already ended.
  - Fix (option A): Link closes the session first. The client gets EOF, releases and exits 0. `reap` SIGTERMs only if it is still running after `CLOSE_GRACE_S` (1 s), or at once if it never said hello.
  - The client no longer prints a line for a clean EOF; every other peer loss still prints it.
  - Real-binary e2e: `tests/e2e/test_session_end_real_client.py` (`make test-brain` now builds hc-client first, and the test passes `HC_STOP_TAP=off`). It checks that a normal end has no stop span and no noise lines, the client exits 0, and a stop from the client gives exactly one stop span.
- **Ctrl-C during imports (LOW).** The console script is now `hc.entry:main` (stdlib only until it calls `cli.main`), so it exits 130 with "hc: interrupted.". A SIGINT before Python installs its own handler still gets the default action, silently.
- The full pytest run took 163 s on this loaded machine (149 s before these tests were added). It was over the 2-minute budget before this change too.
## 2026-12-17: fix-off-stage (Stage Manager strip reported `ok`)
- **Bug (batch A, macOS 27.2):** FixtureApp parked in the Stage Manager strip got `reach ok`. AX still reports its normal window (900×732); the only on-screen layer-0 CG window is the 95×115 strip thumbnail, which passed the old "any on-screen layer-0 window" test. F052's bring-check therefore saw nothing to bring forward.
- **Fix:** with Stage Manager on or unknown, `ok` also needs an on-screen window covering an AX window frame (`Reach.onStage`, ≥ 50% overlap both ways), using the existing time-boxed AX state read once per check. Stage Manager off keeps the old fast path. ADR 0001 update and plan.md § 5.1 carry the evidence.
- **F052 merge note:** `Reach.reachableNow` (branch f052) uses the old CG-only `isOK` test, so a strip thumbnail would read as `reachable` before the bring-forward. Whoever merges second should make the poll use `onStage` when Stage Manager is on/unknown (one time-boxed AX state read per poll).
- Needs a live re-check in the next human batch: strip → `off_stage` exit 4; on stage → `ok`.

## 2026-12-17: F065 batch A deviations (branch fix-f065, not merged)
- **Root cause (both).** `hc-ax-probe-check` timed its observes at 0 / 2.5 / 6.0 s from its own start. The probe
  counts 2.5 s / 6.0 s from the set, which happens inside the first observe after its walk, bundle check, crash
  record and AX write. On the loaded machine that put the "2.5 s" observe under 2.5 s after the set (no sample:
  `ax_partial` per contract, rich only at 6.0) and the "6.0 s" inert observe under 6.0 s (no verdict, so no
  `opaque` and the `false` only at release). The probe and the contract were right; the check tool was wrong.
- Fix: `HCClient/ProbeCheckSampler` times later observes from the end of the first; the tool uses it and
  prints `since_first` and `truncated`. Tests: `ProbeCheckTimingTests` replays the live sequences (set at
  0.4 s; rows 5/49/49 and 5/5/5) with the old schedule and the fixed one.
- Also: FlagGuardrailTests trailing closure in a `for … where` (warning under `--build-tests
  -warnings-as-errors`) now `contains(where:)`.
- Live re-check (check 11 in docs/batches/batch-a.md) still owed.

## 2026-12-17: Batch A automated, closing out
- **Closed with hardware evidence:** F035, F065, F029, F030. Fixes merged: fix-batch-a, fix-off-stage, fix-ax-trust, fix-f065.
- **F052:** live `--runs 5` passes after Rev 7 (focus is always restored; Stage Manager arrival is extended to 800 ms); it is in final review.
- **Still needs the human:** F074 capture (Screen Recording for the host), F093 listen evidence (Dictation assets), F035 revoke mid-run (optional).
## 2026-12-17: tooling-xdist (parallel pytest, launch R2)
- `make test` runs pytest on pytest-xdist 3.9.0 workers (`-n auto --dist worksteal -m "not timing"`), then the 45 `timing` tests (wall-clock budgets) in a serial pass. `make test-serial` runs everything in one process. ADR 0029 has the measurements: best 52.6 s vs 208.6 s serial on the same loaded machine. Collected node ids are identical (9,670), and there were no failures or skips over 3+ runs each (final code).
- New guardrails: every wall-clock test must be marked `timing` (AST scan), and the offline guard is active in every xdist worker (`--dist each` inner run).
- **Test bug fixed:** 195bf13 had moved three `test_table.py` budget comparisons into a comment (`assert min(times)  # ... < 0.005`). The 5 ms budgets are back for 400 and 1,000 rows. Hostile text (~4.4 ms quiet) gets a 4x-rows linearity check plus a 50 ms backstop, like test_fence.
- No isolation bugs showed up under xdist.
- Evaluator MEDIUM fixed: the scan missed `loop.time()`, so `test_pool_drain` and `test_pool_warm` are now marked. The scan now catches any `.time()`, `.monotonic()` or `.perf_counter()` call (and the `_ns` variants), `from time import` and `import time as`. Tests that read a clock with no upper bound are listed in a reasoned `EXEMPT` map (8). After the rebase there are 10,125 tests, 47 marked timing.


## 2026-12-17: F036 Live arming built (branch f036, pending evaluator + security review)
- **Contract:** docs/sprints/F036.md Rev 2 (+ Rev 2.1 build notes); ADR 0030. The pre-act obligations live in F179.
- **Brain/CLI:** `hc run --live` asks for `go live` at a terminal (stdin and stderr TTYs, type-ahead flushed) before
  spawning; otherwise it rehearses with a fixed line (exit 13 retired). `arm_live` is the one `ArmExchange.request`
  site; `LiveState` drives TapWatch, the gate mode (`Session.begin_turn` only) and the dispatcher. Every end disarms
  (stop hook → `disarm{stop}`, `quit`, `error`), drained before close. Armed runs print `ready:` lines; zero acts.
- **Client:** `LiveArming` (atomic, one Live period per process), `LiveHandler` (arm/disarm/act; act while not armed →
  `refused/not_armed`), `SessionGuard` ends Live on every stop and retries a failed release 50 ms later.
- **Merge order:** after F138; F052 also edits ClientApp.swift (rebase whichever lands second).
- **Batch B (manual, FixtureApp):** wrong phrase → Rehearsal line; `go live` → Live header, counter unchanged; Esc Esc
  → stopped + `disarm{stop}`; Secure Keyboard Entry → refusal text; `echo "go live" | hc run … --live` → needs a
  terminal; Ctrl-C at the prompt → exit 130, no client; `kill -9` the client while armed → lost-client stop, run exits,
  next start replays held input.

## 2026-12-17 CHECKPOINT (human going offline; resume from here)
Main locally = origin/main + F036 merge (7f63112) + backlog commit. **Not pushed yet:** two tests flake under xdist (hygiene canary 6-char window vs random hex output; F036 pty test output cut short). Push main once fix-xdist-flakes is merged and green.

| Item | Branch @ tip | Worktree | State | Next step |
|---|---|---|---|---|
| F036 Live arming | f036 @ a7ec673 | agent-a0a2df52f16645585 | Evaluator PASS, security CLEAR; merged locally | after the flakes are fixed: push main, then `tools/features.py pass F036` |
| xdist flakes | fix-xdist-flakes @ 7f63112 (base) | agent-a01ccf9c5e0c09bbf | builder working | merge, run make test, push |
| F179 pre-act hardening | f179 @ 87f7458 | agent-aa0003838703a78f3 | security CLEAR; evaluator FAIL → tests-only delta 87f7458 sent for re-check | evaluator re-check → merge |
| F049 real input (slice 1) | f049 @ f126a1e | agent-ae837c0a129df0eb8 | contract Rev 3 approved; building on f179 | finish build → evaluator + security; merge after F179 |
| F101 menu-bar app | f101 @ dbbb1ac | agent-adf5680fdb2113ac9 | security CLEAR (incl. Stop delta); evaluator reviewing 0831c51 + dbbb1ac | evaluator verdict → merge; dev venv must be rebuilt on a uv-managed Python for live checks (BrainLocator refuses Homebrew Cellar) |
| F180 task bar | f180 @ 78bfcbb | agent-a4fd9b162723d787b | contract Rev 2 approved; building (slice 1 done) on f101 | finish → evaluator + security |
| F183 CLI Live confirm | f183 @ eace40c | agent-ad202d3861a63ae86 | contract Rev 2 approved; waiting | build on f049's tip once F049 is built |
| F165 make demo | f165 @ 5d2e605 | agent-ac802b0e90dfdc9b0 | security CLEAR; LOW delta done; evaluator reviewing bd80fe1 | send the delta to the evaluator → merge |
| Parked | f094, f110 | — | contracts intact | — |
| Stale worktrees to remove | tooling-xdist, f138 | — | merged | `git worktree remove` |

Open human decisions: L3 licence; history rewrite for the old repo path in docs/batches/batch-a.md (3 commits); L1–L16 remainder. Human-only checks: F074 (Screen Recording), F093 (Dictation), F035 revoke mid-run, batch B after F049.
Demo plan (L19): typed commands in `hc run --live` after F049 + F179 + F183 (+ F184). Quit your own Chrome before `make demo`.
## 2026-12-17: F165 `make demo` built (branch f165), awaiting evaluator + security review
- Contract Rev 2 (docs/sprints/F165.md), ADR 0034. `hc.cli.demo` + `make demo` / `make demo-clean`. It is a
  dry run unless `LIVE=1` is given on the command line and a `y` is typed at a tty. Its one folder is
  `~/Library/Application Support/handcuffs/handcuffs-demo/`, which holds the TextEdit doc, the throwaway
  Chrome profile (separate instance, `--user-data-dir`/`--disk-cache-dir`/`--use-mock-keychain`) and
  `skills/`. Notes and Granola are never touched.
- **Proposal for the planner (F140):** a skills-dir override, e.g. `HC_SKILLS_DIR`, that F167's script points
  at `<root>/skills`, so demo skills never reach the real skills folder.
- **F167 risks:** cmd+n in Notes goes to whatever app is frontmost, so the take must check that Notes is
  frontmost first. The cmd+n note lands in the user's real (possibly iCloud) Notes account; demo-clean
  can't remove it, so docs/demo.md must tell the human to delete it.
- Manual check (contract §8) is batched with F167 and needs a tty.

## 2026-12-17: tooling-xdist (parallel pytest, launch R2)
- `make test` runs pytest on pytest-xdist 3.9.0 workers (`-n auto --dist worksteal -m "not timing"`), then the 45 `timing` tests (wall-clock budgets) in a serial pass. `make test-serial` runs everything in one process. ADR 0029 has the measurements: best 52.6 s vs 208.6 s serial on the same loaded machine. Collected node ids are identical (9,670), and there were no failures or skips over 3+ runs each (final code).
- New guardrails: every wall-clock test must be marked `timing` (AST scan), and the offline guard is active in every xdist worker (`--dist each` inner run).
- **Test bug fixed:** 195bf13 had moved three `test_table.py` budget comparisons into a comment (`assert min(times)  # ... < 0.005`). The 5 ms budgets are back for 400 and 1,000 rows. Hostile text (~4.4 ms quiet) gets a 4x-rows linearity check plus a 50 ms backstop, like test_fence.
- No isolation bugs showed up under xdist.
- Evaluator MEDIUM fixed: the scan missed `loop.time()`, so `test_pool_drain` and `test_pool_warm` are now marked. The scan now catches any `.time()`, `.monotonic()` or `.perf_counter()` call (and the `_ns` variants), `from time import` and `import time as`. Tests that read a clock with no upper bound are listed in a reasoned `EXEMPT` map (8). After the rebase there are 10,125 tests, 47 marked timing.

## 2026-12-17: F101 menu-bar app shell built (branch f101, on f036@03e1214 + main; pending evaluator + security review)
- **Contract:** docs/sprints/F101.md Rev 3 plus the Rev 3.1 build notes; ADR 0032. Three slices, each its own green commit.
  - **A (brain):** `hc session`, the app channel (`protocol/app/` v1), the stop-fd pass-through, `task_body.run_one`.
  - **B (client):** `AppStopLine`, `StopTapMonitor.manualStop`.
  - **C (app):** HCAppCore, HCAppUI, HCMenuBar, `make app-dev`, `sign.sh`.
- **Hosting:**
  - The app is a supervisor, never the client: one session tree (brain + client) at a time, in its own session
    and process group. F036's one Live period per client process holds unchanged, and G9 is untouched.
  - Stop writes the stop-line byte first (the client takes the gesture's path, source `button`, with no brain
    involved). Then `stop{}` goes on the channel. Then TERM at 2.0 s and KILL at 2.5 s.
  - A group is gone on ESRCH, or on EPERM after the leader's exit fired.
  - Quit is capped and replies exactly once.
  - The indicator only rises on brain reports and is never persisted.
- **Decision for the human (ADR 0032 residual 5):** `BrainLocator` refuses an interpreter under any group- or
  world-writable directory.
  - This checkout's `.venv/bin/python` points into `/opt/homebrew/Cellar`, which is group-writable (admin).
    So the dev app says "The brain isn't installed where this build expects it".
  - Options:
    - (a) recreate the venv on a uv-managed Python (`uv python install 3.14`, then `uv venv --python-preference only-managed`);
    - (b) allow admin-group-writable dirs owned by the user;
    - (c) wait for F159's bundled interpreter.
  - Proposal: (a) for dev, F159 for release.
- **Hand-offs:**
  - **F120:** add `SessionSpec.live` (built only by its confirmation flow) and an app-sourced consent message. Use a fresh tree for each Live period and retire it when Live ends.
  - **F102:** gets its own channel. The stop line stays stop-only, and the mic state arrives in `state`.
  - **F153:** confirm messages on the app channel. Until then every app-tree confirmation cancels (`AppTreePrompter`).
  - **F157:** in-memory "again" lasts only for one tree; the contract must say what "again" does after a Stop.
  - **F180:** owns the task field. The brain side (`task`) already exists.
- **Guardrails extended:**
  - HCCapture's runtime-name scan (one `posix_spawn` allowance).
  - The lifecycle signal pin (`HCMenuBar/AppSignals.swift`).
  - The F048 write sites.
  - The F034 switch builders.
  - plan § 2.1 (`app` package).
- **Batch B manual checks (FixtureApp only; posts nothing):** run `make app-dev` first, and fix the interpreter
  above, or checks M1–M3 show "brain isn't installed".
  - **M1:** `open app/.build/handcuffs-dev.app`. Check:
    - status item in ≤ 300 ms;
    - the Rehearsal glyph, and "Rehearsal — nothing is sent to your apps";
    - Stop enabled;
    - `ps -o pid,pgid,ppid,stat,comm` shows app → `hc session` → `hc-client`, with brain and client sharing one
      pgid and the brain marked `s`.
  - **M2:** Stop. Check:
    - the client logs `hc-client: stopped`, the tree exits, and a new tree reaches Ready;
    - record click → latch ms (5 samples) and Stop → next tree Ready p50;
    - `kill -STOP <brain>` then Stop: the client still stops, and the group is gone within 2.5 s.
  - **M3:** Quit. `pgrep -g <pgid>` is empty within 2.5 s, also with the brain STOPped. `kill -9 <app>`: brain and
    client gone within 3 s. Relaunch: Rehearsal, with no exit-7 loop. A healthy quit sends no SIGTERM.
  - **M4:** 60 s idle. Record CPU and RSS for the app and for the tree. Double-Esc while idle: record the respawn
    time.
  - **M5:** record whether the client's AX trust follows the app's grant (for F103).
  - **M6:** `HC_SIGNING_MODE=self-signed:<missing identity> make app-dev` gives codesign's error and no bundle
    claiming that mode. With the default, `codesign -dv` says adhoc and the menu line says "ad-hoc signed".
- **F101 security-review delta:**
  - **MEDIUM fixed:** a Stop after a ready timeout while "Stopping…" never escalated. The cause: the timeout set
    `stopIssued` itself, and Stop's early return keyed on pending timers. Now a repeat Stop is byte-only only
    while a watchdog is really armed, and the timeout no longer pre-sets `stopIssued`. Tests: ended(error) then
    timeout; state(stopping) then timeout; repeated stops arm one watchdog.
  - **LOWs fixed:**
    - `ended` arms the watchdog (a brain that ends and then hangs is TERMed at 2 s).
    - The launcher moves the brain's ends to fds >= 10 before dup2 onto 3/4.
    - sign.sh deletes only a `*.app` under the build root. It honours HC_CODESIGN only in a dry run or with
      HC_SIGN_TEST_ROOT, and swaps bundles (old one aside, restored if the move fails).
    - The Swift task encoder enforces 1–2000 code points and a bundle id.
## 2026-12-17: F179 Live pre-act hardening built (branch f179, pending evaluator + security review)
- **Contract:** docs/sprints/F179.md Rev 3 (+ build notes); ADR 0031. Base f036@03e1214 + main. Commits: slice B
  (protocol v1.2 `observation.app_language`, minor 2), slice A (brain), slice C (client) + docs.
- **(a)** host apps from kernel facts only (`hc/core/proc_path.py`: sysctl kinfo_proc read before and after
  `proc_pidpath`; works for root `login`/`sshd`); `ps`/comm gone; any unreadable hop → exit 8.
- **(b)** the gate's language is the app's own (client `AppLanguage`: bundle localizations vs per-app/global
  `AppleLanguages`, null if prefs changed after launch, Electron null); the Mac's is no longer a source.
- **(c)** wait barrier: `ask`, every confirm resolution (`confirm(waited=)` required) and `submit_confirmed` → the
  next app-touching armed-Live action re-observes first; `deny.focus_moved` / `deny.recheck_failed`, no ticket,
  turn ends (exit 11).
- **(d)** `Reach.stageEvidence` (window server + displays, no Screen Recording) gates `ok` and F052's
  `reachableNow`; `PreActReach` re-checks fresh before every act on the observe queue (+ launch-date pid reuse
  check) → `refused/unreachable`; `pre_act_reach` lines in client-events.jsonl.
- **For the planner (F049 notes, proposals):** (1) the client accepts an act whose table_gen is older than its
  latest walk only if the fingerprint is unique in a fresh walk, never by ref; (2) when the act path gains the
  sink, PreActReach must run before any sink call (keep a red-first order test); (3) consider a "settled" second
  pre-act read ~50 ms later (animation frames without AX).
- **Finding:** R1 (prefs newer than launch → null language) makes most long-running apps non-English here (the
  global plist changes often). Fail closed, but noisy: batch B measures; a follow-up could compare values.
- **Batch B (manual):** docs/sprints/F179.md § 10 + R6 + S1/S2 (Stage Manager strip and thumbnails, armed pre-act
  refusal, `exec -a` and the login hop, ssh, TextEdit per-app language and TCC, one Electron app).
- **Security review delta (2 MEDIUM + 4 LOW fixed):** interpreter apps (Python.app) alone are no host (exit 8);
  sandboxed apps report null unless their own `AppleLanguages` domain is read (entitlements via Security
  framework, no TCC); Java/JetBrains/Qt/Flutter/CEF bundles null; parent start ≤ child; `wait` marks the
  barrier; unknown launch date unverified; language only for the verified launch. Backlog per coordinator:
  first-sight AppleLanguages value, stage-evidence transparency/occlusion, unfamiliar-label confirm defence.
- **Evaluator FAIL at 4742e17 (surviving mutants), tests-only delta:** I1/M2 (unreadable hop after an app →
  host_unreadable), I4/M32 and M23 (a large window mostly off every display; a 40/40/20 split across two
  displays: no evidence), M35 (ok reach with no walked root window → off_space, no language, nothing verified),
  refocus equal-gen boundary, stop during a re-observe that shows moved focus → deny.stopped, FOCUS_MOVED printed
  once, `tests/unit/session/test_f179_texts.py` (canary never in an F179 line/record/span). Each mutant (M2, M32,
  M23, M35, `<=`→`<` on gen) was applied in place, seen red, and reverted with git checkout before commit.
- **Re-merge onto main b7cda49 (F036 final + xdist flake fixes), 4 failures fixed:** (1) F036's final live_path
  guardrail pins `begin_turn`'s one ctx store to the Live mode; F179 stored `ui_language` there too. The store
  moved to `Session._turn_language`, registered in `FED_STORE_SITES` and pinned by a new `language_store`
  guardrail (one `replace(self.ctx, ...)` whose only keyword is `ui_language`; planted tests for private_app,
  mode and a second store). (2) F036's pty e2e passed `RunConfig(language=...)`, the Mac-language seam F179
  removed (TypeError in the child, not host detection: the test already injects `host=`); the argument is gone.
## 2026-12-17: F049 Slice 1 built (branch f049, on f179 ebb8332 + f036 fe975de; pending evaluator + security review)
- **Contract:** docs/sprints/F049.md, Rev 3 approved. ADR 0033. Protocol v1.3 (lockstep minor 3): `act.arm_id`, `expires_ns` and `focus_fp`; `bring_forward.arm_id` and `expires_ns`; refusal reasons `expired`, `replayed`, `busy` and `private_mode`; `test_harness` capability; `hello_err test_client`.
- **Brain:**
  - Tickets bind the accepted arm id and a 2 s expiry. A bad binding never burns a decision.
  - The server writes only an outbox act, once.
  - `ActSender` checks stop and expiry synchronously before the write, prints `acting:` only after it, waits 4.5 s for `act_result` and prints one fixed result line. `ready:` is gone.
  - Anything but `verified` ends the turn (exit 11).
- **Client:**
  - `ActChecks` is the ordered ladder. Stopped comes first, and the latch and Live state are re-read after every OS read.
  - `ActExecutor` does keys through the ledger (layout-aware; system combos refused; focus re-checked before every down), insert at the selection (a single `kAXSelectedText` write plus read-back), and launch (trusted location plus basic signature check, background open, running state read from the kernel).
  - Sleep ends Live.
- **Not in this slice:**
  - press, range insert, replace, web fields, scroll and pick answer `failed/unsupported`. Owners: F057–F060 and proposal P1.
  - Bring-forward stays fail closed. Its replay and liveness checks move to F053.
  - `tools/live_harness` and `hc-reach-check launch-trust` are for batch B, not built yet. Their guard rules are in place.
  - Rebased onto F179 87f7458 and main: the ladder's row 12 is now F179's `PreActReach` (verified pid, same launch, window-server stage evidence), run once per act on the observe queue before any effect, again for the settled read; latch and Live are re-read after it and in the effect gate. `StepRecords` keeps only the frontmost pid, window bounds and highest gen.
- **Proposals for the planner:** P1 scroll/pick executors; P2 a Live confirm card in `hc run` (the demo's "quit Chrome"); P3 keystroke typing for fields AX can't set (Chrome web inputs, Electron), with its own security review.
- **Carried notes:** F032's mouse-in-Live check stays open: no button posting in v1. F064 keeps "record start time per ledger entry".
- **Batch B:** see contract § 10 and Rev 3 item 10. FixtureApp only; Chrome and Music only for the read-only signature timing.
- **Flake seen under load (load avg 60-155):** F036's `LiveArmingTests.isLiveFromInsideArmRefusalDoesNotBlock` (a 1 s wall-clock wait on a global-queue task) failed in 2 of 3 full `make test` runs and passed 3/3 alone. F049 doesn't touch that path. Proposal: give it a longer bound or run it in a serial pass (Swift has no timing pass yet). Also once: `tests/unit/lang/test_parser.py::test_long_line_parses_fast` (timing, serial pass), 94 ms vs an 8x ratio bound.
## 2026-12-17: F183 built (branch f183, on f049 d0a09eb; pending evaluator + security review)
- **Contract:** docs/sprints/F183.md, Rev 2 approved, with build notes. ADR 0035. Spec S-5 and plan § 4.4/§ 5.4 updated.
- **What:** in armed Live `hc run`, a held confirm-class decision for an input verb gets the F043/F138 terminal card (`hc.session.live_confirm`).
  - Heads-up decisions are shown as must-approve (no countdown in the CLI until F153).
  - Only exactly `y⏎`/`Y⏎` approves (`judge` tightened).
  - A Yes goes through F179's re-observe, then exactly one ticket via `submit_confirmed`, then F049's send.
  - Every other ending sends nothing and ends the turn: `declined:` line and exit 11; stop exits 15; a lost client 6; SIGINT 130.
  - Input (`Session.hold`) and run output (`hc.cli.out_hold.OutputHold`, no cap) are held while the card is up.
  - The queue is built only after arming and is registered with the stop switch. `run_one(card=)` is passed by `hc run` only (guardrail).
- **Bug found and fixed (F179 code):** `refocus.recheck` recorded a `recheck` span that wasn't an allowed span, with rule ids as outcomes. Every Live re-check after a wait raised with a real timing log, so any Yes ended in an internal error. F179's tests used a span fake. Now `recheck` is in `SPANS`, with outcomes ok/stale/error.
- **Batch B (manual, FixtureApp only):** contract § 10 with Rev 2 R5 (step 6: piped stdin gives `LIVE_NEEDS_TTY` and Rehearsal). The demo's "quit Chrome" is the human's.
- **Flake seen under `-n 4` load:** `tests/unit/core/test_claims.py::test_race_test_catches_a_non_atomic_registry` failed once and passed alone. It is untouched by F183.



## 2026-12-17: F180 menu-bar task input built (branch f180, on f101@dbbb1ac; pending evaluator + security review)
- **Contract:** docs/sprints/F180.md (Rev 1, Rev 2 approved, Rev 2.1 build notes). ADR 0036.
- **Slices:**
  - protocol/app v1.1: task `id`, `progress`, `result`;
  - brain: `hc/app/{progress,result,task_messages}.py`, `hc/cli/app_tasks.py`, and the AppIO FIFO;
  - app: TaskBar model/panel/renderer, the Carbon hot key, the stop route.
- **No edits to `hc/session/*` or `hc/act/*`.** `hc.app` may now import `safety` and `act` (plan § 2.1).
- **Base:** merging current `main` into `f101` conflicts (F036 final vs the F036 copy f101 carries). F101's rebase
  resolves that, and F180 rebases after it.
- **For the security review (ADR 0036 § 3):** progress lines carry `TargetInfo.label`, and only that. It is never
  `near` or a value. It is withheld for secure fields, redacting rules, redacted args, launch and unresolved refs.
  It is display-only and never logged. Fallback if refused: always `null`.
- **Hand-offs** (also in ADR 0036):
  - **F102:** submit transcripts through the bar's submit path, and set `ReservedKeys.pushToTalk` + call
    `Hotkey.validate` for the PTT key.
  - **F185:** change `SubmitRule.decide` (app) and `AppTasks.accept` (brain), and add a `replaced` reason.
  - **F153:** replaces the `confirm_unavailable` and `needs_answer` results.
  - **F157:** builds on the result line.
  - **F120:** no Live control in the bar. Before any Live act from a bar task, either hide the panel (or give up
    key) on submit, or add the panel's frame to the self-window check. The floating panel over the target counts
    as our own window.
  - **F179/F049:** AX focused-app reads may report handcuffs while the bar is key (MC7 records it).
- **Batch B manual checks (FixtureApp only, Rehearsal, after `make app-dev`):**
  - **MC1:** ⌃⌥Space over FixtureApp. Check:
    - the bar shows "In FixtureApp";
    - `lsappinfo front` is still FixtureApp before, during and after typing;
    - typing lands in the bar;
    - record whether ⌃⌥Space registered (the menu shows it checked, not disabled).
  - **MC2:** "click Increment" gives progress lines, then "Planned … Nothing was sent (Rehearsal)."; the counter is
    unchanged.
  - **MC3:** Stop in the bar during a task gives "Stopped." and a fresh tree reaches Ready. Single Esc closes the
    bar only. Esc Esc is still the gesture stop.
  - **MC4:** `tccutil reset Accessibility dev.handcuffs.app` and `tccutil reset ListenEvent dev.handcuffs.app`,
    launch with the brain path broken (no tree), and use the shortcut: no system prompt.
  - **MC5:** open from the menu while Safari is frontmost: "In Safari". Pick FixtureApp in the pop-up: neither app
    is activated (`lsappinfo front` unchanged).
  - **MC6:** relaunch: the history is empty, and `defaults read dev.handcuffs.app` shows only `HCTaskBarHotkey`.
  - **MC7:** with the bar key over FixtureApp, record what the tree's client reports as frontmost and focused
    (`RealFrontmost.report()`, from the dev timing line), then again after submit. `hc observe` can't run beside
    the app's tree: it exits 7 on the run-dir lock.

## 2026-12-18: F050 + F051 built (branch f050, on main 50c6c09; pending evaluator + security review)

- **Contract:** docs/sprints/F050.md, Rev 1 + Rev 2 (approved). ADR 0038 (per-step observe, exact re-verify,
  stale re-plan); ADR 0008's tolerance paragraph is marked superseded. Protocol v1.4: `observe.step`.
- **Client:**
  - `ActWalk.rows` is now the act path's one walk (`ActWiring` calls it; guardrail ReverifyGuardrailTests).
  - ReverifyTests (C1–C5, C9) drive the real observe and act walks on one FakeAXBackend.
  - A step observe leaves the turn's `StepRecords` entry and `verified` alone, so rows 10–12 still compare
    against the turn (StepObserveTests C6–C8; coordinator decision, F051 note).
- **Brain:**
  - `hc.session.step_check` observes before every armed act step (tap/put/keys/scroll/pick) and, after a
    wait, before every app-touching action. Outcomes:
    - `deny.unreachable`: the reach line, exit 4. The client's own `unreachable` is now exit 4 too (was 11).
    - `deny.stale_target`: re-plan.
    - `deny.recheck_failed`: exit 11, or exit 6 when the client is lost.
  - `session.unreachable` holds the reach code for F053.
  - Re-plan on stale: at most 2 per run, with a fixed note carrying only n and m (`hc.session.replan`).
  - One `GenFloor` per run, and the inbox is emptied before each request: no stale observation reuse.
  - Observe spans name their action.
- **Test changes (§ 11.2), all listed in the contract:**
  - Observe counts: `test_live_confirm` 2→4 and 2→3; e2e `test_cancels` 1→2; e2e `test_app_changed_during_card`
    2→3, plus a new `change_from=1` case.
  - `off stage` after a wait is now exit 4.
  - Refocus `Watch` labels plain step observes `step`; `change` applies only to the re-check.
  - The "equal gen" param names gen 41.
  - Armed-Live unit tests that call `submit` directly get `run_support.steady()`, a same-screen step observer.
    Without one, an armed step fails closed (`recheck_failed`).
  - The fake e2e clients count gens up.
- **Proposals for the planner:**
  - **P1:** a reach-only observe (protocol minor) if batch B shows the per-step observe over p50 150 ms.
  - **P2:** F067 should also re-plan after `deny.focus_moved`.
  - **P3:** an `hcfp3` fingerprint without the "— Edited" title suffix (an edit-driven re-plan driver,
    ADR 0038).
- **Batch B (manual, FixtureApp, Live):**
  - Two-step task. Move FixtureApp to the Stage Manager strip between the steps: step 2 is not acted, and the
    reach line is printed.
  - Rename a FixtureApp button between observe and act: `refused (stale)`, then a re-plan.
  - Record per-step observe p50 and p95 over 50 steps in ADR 0038 and docs/benchmarks.md.

## 2026-12-18 CHECKPOINT (in-flight state)
On main and pushed: F036, F138, F174, F052, F179, F101, F165, F049 Slice 1, F183, F180, plus tooling-xdist and fixes. Merged but awaiting batch B (docs/batches/batch-b.md) to close: F049, F179, F183, F101, F165, F180.

| Item | Branch | State | Next |
|---|---|---|---|
| F050+F051 | f050 | contract Rev 2 approved; red tests 1462e75; implementing (protocol v1.4 observe.step) | evaluator + security; then F053/F057/F058 rebase |
| F064 | f064 @ 11ed745 | security CLEAR; evaluator re-checking K21/K25b | merge |
| F107 | f107 | contract Rev 2 approved; building | evaluator + security |
| F053 | f053 | contract Rev 3 approved (hold mode; protocol v1.5) | build after F050 |
| F057 | f057 | contract Rev 2 approved (ADR 0040) | build after F050 |
| F058 | f058 | contract Rev 2 approved (protocol v1.6, ADR 0041) | build after F050 + F053 |
| F102 | f102 | contract being written | contract review; build after F101 passes |
| F109 | f109 | parked per launch.md (contract kept) | post-launch |
ADRs reserved: 0037 F053, 0038 F050, 0039 F064, 0040 F057, 0041 F058, 0042 F107, 0043 F102, 0044 F109.
Human pending: batch B Parts 1–3; L3 licence; Q1 agent name; interpreter choice (1 upgrade uv / 2 chmod); history rewrite decision for the old repo path.
## 2026-12-18: F064 built (branch f064, on main 50c6c09; pending evaluator + security review)
- **Contract:** docs/sprints/F064.md, Rev 2 approved, plus build notes. ADR 0039.
- **Ledger process identity (H1):**
  - Every `HeldLedger` entry records its pid's process start (three-way `ProcessFacts.processStart`, a required
    closure).
  - An up never goes to a reused or gone pid. An unknown read still posts, and a nil start is never posted.
  - Stale entries are purged before flags and the stuck rule.
  - A keys combo pins its first down's start (`expecting:`).
  - The crash replay reads the start before the identity. A writer or record whose start can't be read is left
    for a later start (approval LOWs a/b).
  - The journal caches identity by (pid, start).
- **Reserved shortcuts (H2):** the F180 task-bar presets are refused by keycode at ladder row 17 (`wrong_app`). A
  drift test pins them to `Hotkey.presets`.
- **Focus (H3):** focus is re-checked before every down, and ups are never gated (backlog item struck).
- **Step tests:**
  - T1: the target pid only, with a second frontmost pid.
  - T2: 20 combos in a row, the ledger empty after each, downs and ups paired.
  - T3: a stop at every step and during an up retry, through `StopRelease.handler`.
- **Guardrails:** G-K1 (only the real process-start read reaches a ledger, with planted constants), the test-seam
  scan, and G-K2.
- **Hand-offs:**
  - F102 adds the push-to-talk key to `ReservedShortcuts` if it is a global hot key.
  - Any shortcut recorder must deliver the active spec to the client before it ships.
- **Proposal P1 (for the planner):** a brain hard-deny of system and reserved combos, so no confirm card is shown
  for a combo the client will refuse.
- **Batch B (FixtureApp, Live, from Terminal):**
  1. `keys cmd+n` → a row is added; `lsappinfo front` is Terminal before and after; no stuck ⌘; no
     `held-input-*.json` left. Record whether postToPid reaches a background app's menu key equivalent.
  2. `keys cmd+shift+n` → done, no row, no stuck modifiers.
  3. HCMenuBar on ⌃⌥Space: `keys ctrl+opt+space` → `refused (wrong_app)` and the bar stays closed. Repeat with ⌃⌥⌘T.
  4. 20× `keys cmd+n`: `act_us` p50/p95 (budget p50 < 5 ms).
## 2026-12-18: F053 contract (Rev 3), proposal for the planner
- **Human decision (R1, 2026-12-18):** a brought-forward app stays in front until the task (today: the turn) ends.
  Home comes back at turn end and on every stop path (ADR 0037).
- **Proposal: amend these docs to match** (planner; F053 doesn't edit spec or plan):
  - spec B-2: "focus returned to the user's app at the end of the task, or at once if the bring-forward fails";
  - spec B-3 and F054: define "a bring-forward is in progress" as the bring step and the restore step only, never
    the hold in between;
  - ADR 0001 § 3: "act from behind" becomes "act in front until the task ends, disclosed";
  - plan § 5.1 step 2: point to ADR 0037.
- **R4, for F054:** while the target is held in front, the user's own keystrokes land in it. It is disclosed.
  F053 ends the turn on a user key down during the hold. F054/F056 own the full typing hold, and mouse handling
  if the mouse isn't watched.
## 2026-12-18: F053 bring-forward through the gate built (branch f053; pending evaluator + security review)
- **Contract:** docs/sprints/F053.md Rev 3 (approved), ADR 0037 (proposed). Base main 3102b01 (F050/F051, v1.4).
- **Commits:** session.py split 40bb953; brain phase 1 red a8b27ed / green eb82180; protocol v1.5 red 6100985 /
  green bc3dfd8; brain phase 2 red ebe7817 / green 917c825; client phase 1 red 7f97010 / green fbce6e7; client
  phase 2 red 392f05e / green aebd507; docs (this entry, ADR amendments).
- **Brain:** runtime-only verb `bring_forward` (intent `focus_change`, never parseable); `FocusChangeStage`
  (no verified pid denies, toggle -> confirm_must `focus_change.ask_first`); one ticket kind per decision
  (`safety/ticket_kinds.py`); profile schema 3 (`ask_before_bring_forward`, Q11 off) and `hc run
  --ask-before-bring-forward` (stricter only); `hc.session.bring_forward.step` at the turn's first off_stage
  observation, once per task; F183 card first with the toggle and the post-card re-check
  (`step_check.focus_verdict`); disclosure before the write; outbox-only bring_forward writes; BringResults apart
  from act results; `bring_forward` / `bring_back` spans with `focus_change`; FocusCount and `brought forward: N`;
  hold recorded on ok and `bring_back` from run_turn's finally on every exit (bounded, shielded, also when stopped).
- **Protocol v1.5 (lockstep minor 5):** `bring_forward.hold`, `bring_back`, `bring_back_done` (closed reasons, no
  bundle ids).
- **Client:** bring step with hold + bounded release (650 ms cap; system-wide + per-app agreement; sticky moved-away;
  home launch date; Secure Event Input); live bf ladder (sleep gap, latch, Live, MAC, arm id, expiry, own replay
  window, FocusLease, private_mode, own app, secure input); HoldSlot (take-once, Live- and arm-bound); release on
  stop, disarm, every Live end, peer loss and signal exit; takeover via the stop tap (key and mouse down, own posted
  events excluded by source pid).
- **Deviations (for the evaluator):**
  - The re-observe after a bring-forward is a turn observe (not F050's step observe): the client must record the
    held target as the step's frontmost for row 11 (Rev 2 R2.2 said "StepCheck observe path").
  - `focus_verdict` lives in step_check.py (Rev 3 said session_focus.py): a session_focus <-> step_check import
    cycle otherwise.
  - The F048 "bound once" mutant anchor moved (the dispatcher now issues both kinds from one `issue(...)` call).
  - Client: no separate connection epoch (Live + arm tag cover it: peer loss ends Live); no settle watch in the
    restore step; an unconfirmed home activation reports `left_alone unknown_front`; the service honours the
    body's `hold` (the brain only sends true); a release never waits for the act's lease.
  - Mutants H1-H22 / M18-M23 are killed by the named tests; the evaluator runs them in an isolated copy.
- **Checks:** `make lint` 0; `make test` 0 (pytest 11676 + timing 69; every swift suite passed).
- **Batch B:** docs/sprints/F053.md Rev 3 § 3.14 (B1-B9, record held_ms) plus: no new TCC prompt from the tap's
  mouse mask; an act's own `keys` step does not count as a takeover (eventSourceUnixProcessID for postToPid is
  not documented by Apple; ADR 0037 "Takeover sources").
## 2026-12-18: F057 contract Rev 2 (branch f057; build waits for F050 to merge)
- **Contract:** docs/sprints/F057.md § 14 (evaluator REVISE on 7af5c3d, items 1–8 applied). ADR 0040 reserved.
- **Proposals for the planner (from F057 Rev 2 item 5):**
  - F061/F067: never auto-retry a press after `no_effect` or `unverifiable` without a fresh observe first, and never
    auto-retry a confirm-class press (send, delete, quit, spend, grant) at all.
  - Revisit the brain line `result: not done (no_effect)` wording: a press with no visible effect may still have
    acted later (slow apps), so "not done" may overclaim.

## 2026-12-18: F057 AX press with read-back built (branch f057, on main 3102b01; pending evaluator + security review)
- **Contract:** docs/sprints/F057.md: Rev 1, Rev 2 (approved), and § 14.12 "As built" with six deviations, each
  explained there. ADR 0040.
- **Client:**
  - `tap` → `ActPress`: pre-press checks on a fresh snapshot, then the effect gate, then one never-retried
    `AXPress` on the target that row 14 re-verified, then the read-back (S1 at once, S2 at 8 ms, S3 at 55 ms).
    Any change gives `verified`; complete and unchanged gives `failed/no_effect`; anything else gives
    `unverifiable`.
  - New files:
    - `HCAccess`: `AXPress.swift`, `ReadBack.swift`, `ReadBackReader.swift`, `RealAXPressBackend.swift` (the
      one perform call in app/Sources);
    - `HCClient`: `ActPress.swift`.
  - `ActWorld.press`, a one-line executor case, and the wiring.
- **No brain or protocol change.** `readback` and `ax_error` stay null.
- **Tests:**
  - Swift: ReadBackTests, ActPressTests, ActPressGateTests, ActPressGuardrailTests (G-P1–G-P6, planted).
  - Brain: `tests/e2e/test_run_cli_live_press.py` (E1–E4).
  - Red tests landed first in their own commit.
- **Batch B (FixtureApp only, human present):** contract § 10 B1–B7, plus § 14.6's close-button check.
  - B1 records the real act+verify p50/p95 against the 30/150 ms budget.
  - B2 is `--lying-set`: it must never read `verified`.
## 2026-12-18: F107 Keychain provider keys built (branch f107, on main 4265ed3; pending evaluator + security review)
- **Contract:** docs/sprints/F107.md, Rev 1 + Rev 2. The evaluator approved Rev 2 (REVISE items 1–11 and the ADR
  notes). **ADR 0042.**
- **App (HCAppCore):**
  - **`ProviderKeys`:** the eight brain providers; the service is `handcuffs-<provider>` and the env name is
    `HC_<PROVIDER>_KEY`. `ProviderKey` is redacted everywhere and compares in constant time.
  - **`KeyStore`:** a serial queue that refuses main. A read counts the items by service, then reads the one item's
    data by service and its account. If more than one item matches, it returns `ambiguous`. `set` deletes, then
    adds. The denial memo is value-free and has `resetDenials`.
  - **`RealKeychain`:** the only Security importer. It uses the file-based login keychain with the default ACL:
    no data protection, no sync, no access group or access object.
  - **`KeychainKeySource`:** loads keys off-main at every spawn.
  - **`SessionHostSpawn`:**
    - the key load happens before each spawn, with a generation counter;
    - `.starting` is published at load start;
    - the ready timeout is armed only after the spawn;
    - stale or post-Quit completions are dropped;
    - the host keeps `spec.withoutKeys()`.
  - **`BrainEnvironment`:** carries the keys. `strings` is redacted; `withEnvp` builds the real envp and wipes it
    with `memset_s`.
  - **`RealSpawnLauncher`:** uses `withEnvp` only.
  - **AppDelegate:** wires `KeychainKeySource(store: KeyStore(backend: RealKeychain()))`.
  - No brain production change.
- **Tests (offline; no test touches the real keychain, G-K5):**
  - **Swift:** KeyStoreTests (round trip per provider), KeychainQueryTests (exact SecItem dictionaries via the raw
    CFString values), KeyEnvTests, KeySpawnTests (R5 states), RealLauncherKeyTests (a stand-in brain gets the
    canary in env, not in argv, and no file holds it), and KeyGuardrailTests (G-K1/2/3/5/6 plus planted meta
    tests).
  - **Python:** `test_key_providers_parity` (G-K4); `test_key_env_spawn` (G-K7: only `cli/spawn.py`'s Popen, with
    an explicit filtered env, is reachable from `hc session`); `e2e/test_app_session_keys`. The e2e test runs
    `hc session` with the real Anthropic adapter over a MockTransport, under 401 and 200 answers. It confirms the
    key was sent, then scans the app-channel lines, the brain's stderr, the timing log and every file under
    HOME/TMPDIR, and finds no key. It also checks that the client env holds no `HC_*_KEY` and that a planted leak
    is caught.
- **Setting a key until F154:**
  - set with `security add-generic-password -U -s handcuffs-<provider> -a "$USER" -w`;
  - delete with `security delete-generic-password -s handcuffs-<provider>`;
  - then Stop or relaunch.
- **Batch B:** new checks 4.8 K1–K5 cover which prompt appears (possibly the login password, because of the
  partition list), whether it returns after a rebuild, the launch delay, the ACL dump, and rotation/deletion. MC2
  should now plan.
- **For the planner (F154):**
  - narrow the injected keys to the routed providers;
  - add UI calling `KeyStore.set/delete/status/resetDenials` off-main;
  - keep the entered value in the field if delete-then-add fails;
  - custom `key_env` names get nothing from the app.
- **2026-12-18, F107 security review CLEAR; three LOWs fixed (red c56c010, then green):**
  - **L1:** G-K5 now bans the bare real-backend identifier in every test file, and in every source except its
    own file and a single mention in AppDelegate. Planted cases cover `.init()`, a type annotation and a factory.
  - **L2:** ADR 0042 and batch B 4.8 now say to relaunch the app after a denied or cancelled prompt (-128 or
    -25293); Stop doesn't clear the denial memo until F154 wires `resetDenials`.
  - **L4:** a Stop while a key load is pending drops that load's keys unspawned, and the next tree gets a fresh
    load.
  - L3 (inject keys only for routed providers) is now an F154 acceptance item; L5 goes to the backlog
    (coordinator files both).
- **2026-12-18, F107 evaluator FAIL (mutant 14 survived) fixed (red 83ddbe6, then green):** `withEnvp` takes an
  internal `wipe:` seam that defaults to `BrainEnvironment.wipe`. A new test checks it is called once per envp
  buffer, with the buffer's full size and while the line is still intact (before free). With the wipe line
  deleted, that test fails (checked by hand). LOW 2: `theKeychainSourceLoadsOffTheCallersQueue` now dispatches
  asynchronously and waits with timeouts, so a load that turned synchronous fails instead of hanging.
- **2026-12-18, fix-confirm-tty (launch-blocking, batch B): Live cards and heads-ups cancelled at once (ADR 0046).**
  - Cause 1: `TerminalPrompter` compared stdin's `st_rdev` with an fd opened from `/dev/tty`. On macOS that fd
    is the generic `/dev/tty` device (2/0), never the pty's, so every card was UNAVAILABLE.
  - Cause 2 (found by the new real-pty test): kqueue rejects a `/dev/tty` fd (`EINVAL` from `add_reader`), so even
    with the check fixed, the shown card cancelled with `OTHER`.
  - Fix: open `os.ttyname(stdin)` (`O_NOCTTY`) and check the opened fd: the same `st_rdev` as stdin, and
    `tcgetpgrp` succeeds on both and agrees (`ENOTTY` unless it is our controlling terminal). The foreground
    check is unchanged.
  - Tests: `test_confirm_terminal_real_tty.py` runs the unfaked prompter in a child whose controlling terminal is
    a pty. Positives: `y⏎` approves a card; a heads-up is visible and takes `y⏎`. Negatives (cancel unshown):
    stdin on another pty, stdin a pipe, a background group, no controlling terminal. Mutant: `/dev/tty` with
    `st_rdev` fails both positives.
  - The `--live` phrase prompt never used `/dev/tty` (ttyname of stdin vs stderr, blocking reads), so it was
    unaffected.
  - Lesson: in-process pty fakes can't stand in for the controlling terminal. Any terminal check needs a
    real-ctty child test.
- **2026-12-18, fix-focus-flag (live batch B; red 75e37be, then green):** FixtureApp reports `AXFocused = true`
  on every visible outline cell as well as on the focused Title field, so `hc observe` showed 16 rows
  `focused`, the brain counted several as unknown focus, and hard-deny denied every non-safe `keys` action
  (`deny.secure_field`). This blocked F049's live checks.
  - **Fix:** `AXBackend.focusedElement(of:)` reads the app element's `kAXFocusedUIElementAttribute` once per
    walk, after the app's timeout is set and before the windows. Only the row whose element is equal to it
    (`CFEqual`, via `AXNode ==`) is flagged `focused`. No element's own `AXFocused` is read any more. If the
    app reports no focused element, the read fails, or the element isn't in the walked tree, nothing is
    flagged, and the brain stays fail-closed (unknown focus denies non-safe keys). A timeout stops the walk.
  - **One source of truth:** `RealAXEditBackend.focusedElement` (the act path's per-key check, ActWorld
    `focus`) now calls `RealAXBackend.focusedElement`. A guardrail test checks that the attribute is read in
    one HCAccess file only, so the focus the gate judged and the focus checked at act time can't diverge.
  - **Unchanged:** the brain's rule (several focused rows = unknown), kept as defence in depth.
  - **Consumers checked:**
    - F049 `focus_fp` per key: ActChecks `judgeFocus` matches the AX focused node against the walked rows.
    - F179 `focused_fingerprint`: the refocus snapshot and the step_check wait barrier both want exactly one
      focused row.
    - Resolver `focused()`, plus hard-deny `_secure` and intent classification of keys/paste.
    - The `insert` path: the target must be the focused node.
    All of these read the flag or AXFocusedUIElement, and now agree. Fingerprints don't include flags, so
    no fingerprint changed.
  - **Performance:** one app-level call per walk instead of one `AXFocused` read per row. The F137 container
    tree went from 160 to 146 calls, and its pinned count was updated.
  - **Tests:** FocusTests uses a FixtureApp-shaped fake with 15 self-focused cells, and covers a focused
    element outside the tree, nil, missing, throw, timeout, a secure focused field, one read per walk, and
    the one-reader guardrail. Reverting to per-node `AXFocused` fails the FixtureApp test (16 rows flagged).
    The brain's `test_focus_rows` checks that one focused row allows `cmd+b`, and that several rows, none, or
    a secure one deny it.
  - **Test run:** `make lint` was 0. `make test` was red only on load flakes, with the load average at 60–190
    from parallel sessions: `test_server_stop::test_a_deeply_nested_stop_line…` (a 2 s `until` while
    decoding 200k-deep JSON), plus `test_sse_limits` linearity and the Swift `LargeArrayTests` ratio once.
    Each passes when run alone. The server-stop test also fails on main (3736065) under `make test-brain` at
    this load, so it is a pre-existing load flake.
  - **Mutant check:** with the per-node `AXFocused` read restored, nine walk tests fail.
  - **Live re-check:** `hc observe --app FixtureApp` should show one `focused` row.
- **2026-12-18, fix-child-session (security LOW from the fix-confirm-tty review; ADR 0046 addendum, ADR 0035 residual).**
  - Finding: on macOS, TIOCSTI lets any process in hc's session push `y⏎` into the terminal the Live confirm card
    reads. hc started its children in its own session.
  - Fix: every child leads its own session (`start_new_session=True`, so no controlling terminal and TIOCSTI gets
    EACCES). Sites: the client (`cli/spawn.py`), git for hygiene (`cli/hygiene/gitproc.py`), and `open`/`ps` for the
    demo (`cli/demo/apps.py`). Exception: an app tree's client stays in the tree's group (`spawn.own_session(env)`
    is False only when the app's stop line is set). The app signals that group (ADR 0032), and the tree has no
    terminal.
  - Tests: G-S1 guardrail (every starter under brain/hc; planted metas; each real site with its keyword
    stripped). G-B3 now allows only `start_new_session=own_session(env)`. A real-pty test shows an `hc run`-shaped
    client gets EACCES, an app-tree client gets EACCES, and the control (same session) injects `y\n`. An e2e on a
    real controlling terminal: Ctrl-C reaches only the brain, which exits 130 with `hc: interrupted.`, the client
    never sees SIGINT and none is left.
  - Behaviour change: terminal Ctrl-C/Ctrl-Z/hangup no longer reach the client. The brain's own teardown ends it
    (EOF, then SIGTERM, then SIGKILL). Batch B should confirm live that the client keeps its Accessibility trust and
    that `pgrep -fl hc-client || echo none` prints `none` after Ctrl-C.
  - `new_session` was taken by the ticket-keys guardrail (G ticket_keys), so the predicate is `own_session`.
- **2026-12-18, fix-server-long-line (investigation only, no code change; stuck → writing down what's missing).**
  - Flake: `test_server_stop::test_a_deeply_nested_stop_line…` times out at `until(len(h.got) == 2)` (a clean
    TimeoutError after the deadline, not a blocked loop: the failing timing pass ran ~20 s longer) only inside
    loaded `make test` runs. No `hc.server` warning was captured, so the server task did not die with an exception.
  - Refuted: "the line reader depends on chunk boundaries". The 400 KB line is under MAX_LINE (4 MiB), so
    `readuntil` never takes the limit path; a deterministic fuzz feeding 400-deep + 200 000-deep + bad stop to
    `_read_line` in random chunk sizes (1 B to 256 KB, with yields) found both stops in 100/100 runs.
  - Also refuted: GC running at depth during the decode (0 collections happen inside the C decoder on 3.14);
    slow decode (2–17 ms, RecursionError after ~8 MB of C stack); ENOBUFS on loaded AF_UNIX sends (24 parallel
    hammers, none).
  - Not reproduced: 200–600 reps under `-n 8/16` with 40 CPU burners, 600 reps inside a full parallel pass, the
    timing pass ×7 with a concurrent full parallel pass (load 30–60). 0 failures.
  - Missing: failure-time state. Next step is a diagnostic in the test that, on timeout, prints `h.events`,
    the server task's stack, the server reader's buffer length / `_paused` / transport `is_reading()`, an
    `fstat` of both fds, the client's write-buffer size and live thread names. That tells apart "bytes never
    arrived" (client transport error, stolen or closed fd) from "the server is stuck elsewhere". Leave the test
    in the timing pass with its 20 s deadlines until that is known.
## 2026-12-18: F053 review deltas (security review, evaluator FAIL at 6f55a59, security re-check)
- **Merges of main:** 7e27379 (fix-confirm-tty, fix-focus-flag, F107) and ad16f1f (F057, fix-child-session, ruff
  --no-cache). One code conflict, `ActWiring.swift`: F057's `press:` IO kept alongside F053's shared ArmTag,
  SleepGap, FocusLease and HoldSlot. ActChecks merged cleanly: row 7 (lease) and 7b (hold moved away) sit with
  F057's press rows.
- **Security review (c1545ed red / 4fc13f0 green):**
  - L5a: a stop restores home; input within 3 s before the stop is the gesture itself.
  - L5b: a confirm card during a hold ends the hold first; `y` re-brings through the gate (cap 2 per task).
  - L1 / L2 / L4: the notice name is escaped; the tap fires the stop before the takeover hook; the disclosure
    wording is "ends the task after the current step".
- **Evaluator FAIL items (55d7377, e2dd568, 47ff933):**
  - I001 import order (a stale ruff cache had hidden it);
  - the pty e2e `tests/e2e/test_run_cli_bring_forward.py`;
  - the parse_args test;
  - `bring_back` on every exit code;
  - one bring-forward per task across a re-plan;
  - `test_app_tree_never_brings_forward`, `test_bring_forward_and_act_serialised`,
    `test_slow_done_inside_window_is_used`;
  - the card-during-a-hold ordering test.
- **Security re-check (47ff933):**
  - Item 8: the stop grace applies only to double Esc and the manual Stop (`abort(reason:)`). Peer loss, disarm,
    signal and errors after recent input leave the user alone.
  - Optional LOW: no re-bring after the card's `bring_back` came back `user_moved`.
- **Batch B additions:** does opening the menu-bar Stop menu change the frontmost app (if so, a click-to-stop
  leaves home alone)?
## 2026-12-18: F058 build (range text insert, protocol v1.6, ADR 0041)
- **Base:** f058 rebased onto main 5563ffd (F050 v1.4, F053 v1.5, F057, F064 merged). Contract Rev 2 approved plus one LOW (a failed step 6 re-read → `failed/stale`).
- **Built:**
  - `HCClient/TextInsert.swift` handles all three `insert` modes. `ActExecutor` only dispatches to it, and Slice 1's insert body is gone.
  - `ActEdit` and `AXEditBackend` gain `canSetSelectedRange` and `setSelectedRange`. The real one is `AXValueCreate(.cfRange)` + `kAXSelectedTextRangeAttribute`.
  - The executor gains an `onPlan` seam (F062 journals here) and `note` (the cause-only `insert.restore_skipped` line).
  - Protocol v1.6: `failure_reason` += `mismatch`, `stale`.
- **Intentional test changes:**
  - ActExecutorTests: the insert writes the range first; erroring writes that read back unchanged; `at end` left the unsupported list.
  - Guardrails: the selected-text write now lives in TextInsert.swift; the edit backend does exactly two sets.
  - ReverifyTests: the Name field's range is settable.
  - Minor-6 goldens and parametrizes.
  - `act_result--failed-refusal-reason` now uses `not_armed`.
- **Undo gap:** F062 blocks any user-facing build that enables Live inserts. Until then Live insert is batch-B-only (FixtureApp, `handcuffs-*`). Text selected by the user between the step 6 re-read and the write is lost and can't be undone until F062. F062 must journal F058's `InsertPlan` at `onPlan` (as well as the F049/F184 inserts its note already names).
- **Batch B (FixtureApp Notes, Live, human present):** docs/sprints/F058.md § 9, items 1–8. They cover the bold run kept at end and start; at selection with and without a selection; a Title newline refused; Password refused; 50 inserts p50/p95; and a ⌘Z check.
- **Planner proposals (features.json not edited):**
  - P1: range insert into a target that isn't focused (would amend ADR 0033 row 16).
  - P2: bounded read-back for documents over 20,000 units.
  - P3: an anchor-based `put … at after "<text>"`.

## 2026-12-18 CHECKPOINT 2 (coordinator)
Merged and pushed since checkpoint 1: F064, F050+F051, F107, F057 (+ S0 test fix), F053 (hold, R1-conform stop restore, card-before-hold), fix-confirm-tty (ADR 0046; cards were broken on every Mac), fix-focus-flag (focused row = app AXFocusedUIElement), fix-child-session (TIOCSTI closed), make lint --no-cache, deeply-nested stop-line flake root-caused (3.14 stack-based JSON limit) and fixed. Main green: lint 0, 11776 + 75 timing, Swift green.
Live batch B (run by the coordinator, human-authorized "you perform all tests", FixtureApp/TextEdit scratch only): 1.1 a–d,f,g as expected; 1.1e refused safely but showed the generic tap line (FixtureApp itself held secure input at client start) → note for F036; 3.1 as expected (p50 6.6 ms); 3.2 partial (strip reads off-screen x=-225; hover unmeasurable without SR); 4.1 as expected. Found live: confirm cards broken (fixed), focus flag (fixed), dev app freezes on main thread waiting for a ~/Documents TCC prompt (BrainLocator open() on main; backlog → F154/F101 fix), leaked "stubborn" stand-in brains from F101 tests (backlog).
Blocked: Mac locked (loginwindow front); Documents TCC dialog for handcuffs-dev pending human (Allow, or Don't Allow + move repo out of ~/Documents).
In flight: F102 (evaluator), F058 (building, v1.6). Next live: 1.2–1.6, Part 2, 3.3, F057/F053 B-checks, Part 4 after the dialog.

## 2026-12-18: F061 build (step outcome model, ADR 0047; branch f061 on main f83f1bd; pending evaluator + security review)
- **Contract:** docs/sprints/F061.md, Rev 1 + Rev 2 (§ 11, evaluator approved 73f5383; the stricter `model_exempt` accepted as written).
- **Built:**
  - `hc/session/outcome.py`: `classify` (kind / cause / effect, pair checks, fail closed) and `failure_note` (built, not wired; F067 wires it).
  - `hc/session/outcome_log.py`: per-session records, per-(agent, app) counts and `consecutive`, the run summary line + record.
  - `hc/session/verify_step.py`: `settle` (one record per sent act; the unverifiable check with a bounded step after-observe and the model exemption) and `run_summary` (from a `finally` in `_turns`).
  - Small wiring:
    - `Dispatched.act_us` (one line, plus one in act_send);
    - `StepVerdict.selected` (not part of equality), passed to `session.step_before`;
    - `ShownResolver.selected` / `any_secure`;
    - `run_once` call sites (389 lines).
  - Client:
    - the press `invalidElement` answers `unverifiable`;
    - keys: once the key down went out, a stop, disarm or sealed down answers `unverifiable` with `act_us`.
  - ADR 0047. Dated notes in ADR 0018 ("Later checks"), 0033 and 0040. The two F057 backlog items are marked taken.
- **Deviations from the contract (for the evaluator):**
  - **`settle_card` dropped:** `_after_card` calls `settle` directly right after `resolve`. A generic wrapper returned Any under mypy strict.
  - **No after-observe for model-exempt actions:** the heuristic can't use it (no value is sent), so it would only add latency. This is stricter and faster than § 11.7.
  - **T33 is a bounded real-time test, not a FakeClock one:** the observe wait runs on asyncio's clock. It covers `AFTER_OBSERVE_LIMIT_S` 2.25 and `WORST_CASE_S` 2.70 as constants, a 5 s grace cut by a patched bound, and `@pytest.mark.timing`.
  - **The T34 "secure target" case is a direct `model_exempt` test:** the gate denies a tap on a secure row before any act is sent.
  - **T35 is the direct settle test** (Dispatched with `act=None` / with `bring`), not a full off-stage turn.
  - **T13 typed text:** the existing `acting:` line already prints `put` text (F049). So `TYPED-MARKER` is asserted absent from decisions requests, outcome/summary records, spans and logs, not from every printed line.
- **Intentional test changes:**
  - Swift: ActPressTests `anInvalidElementAtThePressIsUnverifiable` (was …IsStale).
  - Swift, keys tests that stop after the key down now expect `unverifiable` with `act_us`, where they expected `refused/stopped` or `refused/not_armed` before:
    - ActExecutorTests `releaseAllBetweenKeyUpAndModifierUpsIsNotAFailure`;
    - ActKeysTests `aStopAtEveryStepPostsEveryUp` steps 3–6, `aStopDuringAnUpRetry` and `upsAreNeverGated`.
  - step_support: StepLink `readback` / `act_us`, live_rig `decisions`.
  - Guardrails: action_paths AGENT_SITES gains verify_step `_record`.
- **Batch B:** docs/sprints/F061.md § 9 B1–B3, § 11.16 B4–B5. B5 (planner informed) waits for F067.
- **Planner proposals (features.json not edited):**
  - Widen the step_done Readback with value/title only after ADR 0018 Consequences and the S-14 disclosure are extended.
  - Reword `result: not done (no_effect)` (the F057 proposal still stands).
- **Evaluator FAIL on e482cc9, fixed (contract § 12):**
  - **A tracked stop during the result wait** now settles the written act through `ActSender.take_written()`. It records unverifiable/stopped and prints the stopped `result:` line, then the summary. This covers the plain and confirm paths (test_verify_stop.py).
  - **M19:** the target label is asserted absent from the outcome and summary records.
  - **T15:** `judged_source` is asserted None for the keys record.
  - **Dead code:** the last line of `model_exempt` and `ShownResolver.any_secure` are removed.

## 2026-12-18: F102 contract Rev 2 (branch f102; contract only, not built)
- **Contract:** docs/sprints/F102.md Rev 1 plus Rev 2 (evaluator REVISE on 4ca5c03, 18 items), with ADR 0043
  planned.
- **Design:**
  - The app owns the Carbon hold key (press and release), the mic indicator and the one microphone request.
  - The client captures and transcribes (`HCAudio`; the new `begin(id:)` seam).
  - The brain relays, then warms a held route.
  - The final transcript is submitted through the task bar's one submit path.
- **Deviation from launch.md 4.1b (coordinator decision 2026-12-18):** F102 is not gated on F185 for build or merge.
  - Until F185 lands, a push-to-talk press while a task runs is refused busy with a clear line.
  - **F185** owns press-while-working semantics. It changes `PTTModel.press` and `SubmitRule` together.
- **Protocol:** brain ↔ client goes to v1.7 (after F050 = 4, F053 = 5, F058 = 6). The renumber rule is in the
  contract (Rev 2 R1).
- **App channel 1.2, first merge wins:** F102 (`listen`/`mic`/`heard`), F109 (parked, also claims 1.2), F153 and
  F185. Whichever merges first keeps 1.2; later ones renumber at rebase (CHANGELOG and header only).
- **Hand-offs:**
  - **F153:** never accept voice (`heard`) as a confirmation answer.
  - **F104:** owns the onboarding Microphone step and batch B MB1's TCC-responsibility finding.
  - **F094:** endpointing and its setting.
  - **Shortcut recorder:** a future recorder must update both reserved tables, including F064's client
    `ReservedShortcuts`.
- **Lanes when built:** app, protocol, brain-session (`router.py`), client-safety (`ClientApp.swift`) and client-act
  (the `ReservedShortcuts` table only).

## 2026-12-18: F102 push-to-talk built (branch f102, on main 9a7b05d; pending evaluator + security review)
- **Contract:** docs/sprints/F102.md, Rev 1 to Rev 3.1, approved. ADR 0043. plan.md got § 2.2 (the push-to-talk
  paragraph), the § 3 row and the § 4.4 spans.
- **Slices** (each one red then green, except the minor bump):
  - protocol v1.7: `listen` / `listen_status`, with the minor bump isolated in b7522c2;
  - app channel 1.2: `listen` / `mic` / `heard`;
  - brain: `VoiceRelay`, `WarmRoute`, `voice_support`, the AppIO voice lines, spans `ptt_start` / `ptt_relay`;
  - HCAudio: `begin(id:)`, id-tagged `onStatus`, `.badID`;
  - client: `VoiceWiring` / `VoiceLive`, the hello microphone permission;
  - app: the hotkey roles, `HotkeyDispatch`, `PTTModel`, the indicator, the menu, `MicAccess`, the Info.plist key,
    and the push-to-talk entries in `ReservedShortcuts`.
- **Deviations from the contract:**
  - The refusal reasons are `stt_assets_not_installed` (and the other stt names) so they match HCAudio's raw
    values; the contract said `stt_assets_missing`.
  - The minor bump is one commit, not red then green, so a rebase can renumber it in one place.
  - The e2e proves the warmed route is reused at the route level: the factory is called once, the task takes the
    held route, and the UDS server sees one accept, a HEAD before the final. The turn uses FakeProvider. That a
    pool reuses its connection is F090's evidence.
  - `hc.app` keeps its own copy of the listen states and reasons, because plan § 2.1 forbids `hc.app` from
    importing wire. A test holds the copy equal.
  - `max_duration` and `finishing` are reported as they come; the app maps both to `finishing`.
- **Guardrails amended, each with a reason:**
  - the F093 audio scan: the wiring file is now `HCClient/VoiceLive.swift`; the client links HCAudio while the app
    targets still don't; `HCMenuBar/MicAccess.swift` may request the microphone permission;
  - the action-path registry: `listen_message`, `warm_pool`, `Tree._warm_pool` and `Tree._span` (telemetry agent
    fields);
  - the type-count tests now follow the plan table instead of a hard-coded number;
  - the F180 FakeRegistrar now registers per role.
- **Rebase at merge:**
  - protocol minor 7 waits for F050 (v1.4), F053 (v1.5) and F058 (v1.6), or renumbers;
  - app channel 1.2 follows the first-merge-wins rule.
- **Batch B (human, FixtureApp only, Rehearsal; install the speech assets first, see batch A F093):** MB1–MB10 in
  the contract (§ 10, Rev 2). In short:
  - MB1: the permission prompt, and whether the client's capture uses the app's grant;
  - MB2: our indicator against the orange mic dot;
  - MB3: real speech, "click Increment";
  - MB4: timing;
  - MB5: release with a modifier let go first, and key repeat;
  - MB6: the defaults keys, and no audio files written;
  - MB7: speech played from the speakers;
  - MB8: `kill -9` while holding;
  - MB9: Secure Event Input;
  - MB10: cold-start latency.
## 2026-12-18: F154 contract Rev 2 (model setup; evaluator REVISE on 79db08b)
- **Contract:** docs/sprints/F154.md Rev 2 (full rewrite). ADR 0050 to be written at build time.
- **Coordinator decisions:**
  - D1: Stop is not greyed out (F101 I1/M22 stand). F154's required item R-C ("grey out Stop during a pending key
    load") is met by F107 L4 (a Stop during the load drops its keys unspawned) plus the menu line "Waiting for the
    keychain…".
  - D2: with no saved `setup.v1` choice, the routed provider comes from `routing.toml`'s `[planner] provider`. It is
    read through fd checks and a strict scanner, fails closed to no key, and is never persisted. Hand-written
    setups (batch B) keep working.
  - D3: any non-usual host is labelled "custom host: <ascii host>".
  - Test connection is split out of F154 (no brain change in F154).
- **Planner proposal (features.json not edited): "Test saved setup" in the app (follow-up to F154).**
  Requirements (evaluator's list, Rev 2 review):
  - the app drains stdout and stderr past their caps (test: 64 KiB on stderr never blocks the child);
  - `waitpid` and both pipes closed on every path (success, timeout, cancel, spawn failure);
  - exactly one `check planner` line and at most one `check decisions` line, else "doesn't understand";
  - the stand-in brain stub runs with a temp HOME/TMPDIR;
  - G-K2 amended to exactly two `withEnvp` callers.
  Rev 1's design (one `check <job> <reason>` line per job from a fixed set, no numbers, reason from a structured
  `ProviderError.kind`, stderr discarded, 30 s deadline, process group kill, disclosure before the first test,
  canary scan) is the starting point.
## 2026-12-18: F154 model setup built (branch f154; contract Rev 2.1 approved; ADR 0050; pending evaluator + security review)
- **Base:** f154 from main f83f1bd, with main 97f4e7c (F102 push-to-talk) merged in at eeb61b0. The red commit is
  4138dd2, then green.
- **App (HCAppCore):**
  - Choices and the file:
    - `ModelCatalog`: pinned cloud ids, checked 2026-12-18.
    - `SetupAddress`: httpx-parity normalisation, refusing more than the brain does.
    - `ModelChoice`: the custom-host rule and labels.
    - `RoutingRender`: the only producer of routing.toml bytes.
  - Files:
    - `SetupFiles` / `RoutingPeek`: descriptor-checked owned-file reads.
    - `RoutingWriter`: atomic, 0600/0700, flock'd single writer, off-main, confirms a foreign file, and calls a hook
      right after the rename.
  - Routing:
    - `RoutingScan`: a strict TOML subset; `key_env` in `[planner]` means no key.
    - `RoutedResolver`: the saved choice, else the scanned file, else none. Never persisted.
  - Keys and setup:
    - `SetupStore`: `setup.v1`.
    - `SecretText`: redacted, one consumer.
    - `ModelSetupModel` / `ModelSetupViewModel`.
    - `KeyStore.loadAll(only:)` and `stored()`.
    - `KeychainKeySource(store:routed:)` with value-free `KeyFacts`.
  - Host and menu:
    - `Snapshot.keysPending/keyIssue/routing`.
    - `SessionHost.reload()`: retry in `.failed`.
    - The menu gains the waiting line, the model line, "Model setup…" and "Try the keychain again". Stop is never
      greyed out (D1).
- **App (HCAppUI / HCMenuBar):** `ModelSetupPanel` (non-activating, NSSecureTextField). `ModelSetupWiring` builds
  the only Application Support path. AppDelegate shares one `KeyStore` between the key source and setup. The
  AppSettings allowlist gains `setup.v1`.
- **Tests (offline; FakeKeychain, temp folders; never the real keychain or the real Application Support):**
  - Goldens, under tests/golden:
    - `routing_setup`: 23 goldens, plus refused.json (23) and vectors.json (86).
    - `routing_scan`: 75 files, 43 adversarial.
  - Python `tests/unit/setup/`: every golden passes the brain's strict loader with the manifest's route, label and
    host; refusals are matched by the brain or marked stricter, and each stricter mark is proven; vectors agree
    with `check_model`, `check_base_url` and httpx; the scanner's answers agree with `tomllib`.
  - Swift tests: listed in contract "Build notes". Intentional F107/F101 test changes:
    - KeySpawnTests: the keychain source takes `routed:`.
    - KeyGuardrailTests G-K6: the wiring is the shared `keyStore` plus `routed: setup.resolver`, with a planted
      unrouted source; G-K3 key files += SecretText, ModelSetupModel, SetupStore, RoutedProviders.
- **Mutants checked by hand:** 29 (`reload` calls `start()` in `.failed`) turns `reloadInFailedUsesRetry` red.
- **For the coordinator:** F102's `PushToTalk.defaultsKey` isn't in AppSettings' allowlist on main, so the
  push-to-talk key choice isn't persisted across launches. F154 doesn't change it. It's a one-line follow-up if
  wanted (G-S3 would then list it).
- **Batch B:** contract § 11, S-B1, S-B2 and S-B4 to S-B10.

## 2026-12-18 — fix: bar tasks misreported as "the connection to the app was lost" (branch fix-app-unreachable-misreport)
- **Root cause (live, handcuffs-dev.app):** every app-tree task ended `failed/client_lost`. Timing log: no `observe` span
  in any app tree, only `stop` (peer_lost) then `warm` cancelled. The unified log for the app's hc-client (pid 92150)
  shows tccd `kTCCServiceAccessibility` authValue=0 (denied) with responsible process dev.handcuffs.app; at the first
  observe, `Reach.check` threw `accessibilityNotTrusted` and ObserveService terminated the client with exit 3. The
  brain saw a lost client; `AppTasks.run`'s `finally` classified the task at the stop, before `Link._run` could read
  the client's exit code (which `hc run` already turns into exit 3 + "grant Accessibility"). `hc run` from Cursor
  worked because its client's TCC responsible process is Cursor (granted). Not off-stage related: the off-stage
  Rehearsal path already reports `failed/unreachable` (now covered by an app-tree e2e test).
- **Fix:** a lost client's task result is deferred to `AppTasks.abandon(code)` at the tree's end with the link's
  outcome; `classify` maps peer_lost + code 3 → `failed/not_trusted`; other lost clients stay `client_lost`.
  Task bar texts: not_trusted "…doesn't have Accessibility access — turn it on in System Settings"; unreachable
  "the app's window isn't showing right now — bring it on screen and try again".
- **Human action:** grant Accessibility to handcuffs-dev.app again (System Settings › Privacy & Security ›
  Accessibility; remove and re-add after a rebuild if the ad-hoc signature changed). Input Monitoring
  (ListenEvent) was also authValue=0 for it.
- The tree still ends when its client exits (one client per tree); the app respawns one. Proposed (planner):
  surface not_trusted in the app before a task is typed (client hello could report AX trust).

## 2026-12-18: fix-mic-entitlement (branch fix-mic-entitlement, on main 923c6d3; pending evaluator + security review)
- **Bug (batch B MB1):** holding ⌃⌥V in handcuffs-dev.app never showed the microphone prompt. tccd said
  kTCCServiceMicrophone "requires entitlement com.apple.security.device.audio-input" under the hardened runtime,
  then "Policy disallows prompt for Sub:{dev.handcuffs.app}". `sign.sh` used `--options runtime` with no
  entitlements.
- **Fix:** added `app/Support/HCMenuBar.entitlements`, which holds exactly `com.apple.security.device.audio-input`
  = true. `sign.sh` passes `--entitlements` in every mode, so F158's Developer ID path inherits it.
  - A missing or malformed file is refused before signing.
  - `HC_SIGN_ENTITLEMENTS` is honoured only under `HC_SIGN_TEST_ROOT`; dry runs print the committed path.
- **Tests (red first), all in `tests/unit/tools/test_sign_script.py`:**
  - the file is exactly that one key;
  - the dry-run and fake-codesign argv include `--entitlements`;
  - a missing file is refused;
  - the override is ignored outside a test root;
  - the real `/usr/bin/codesign` ad-hoc signs a throwaway bundle (a copy of /usr/bin/true, offline), giving
    `flags=0x10002(adhoc,runtime)` and exactly that entitlement;
  - the built `app/.build/handcuffs-dev.app` is checked the same way, skipped when `make app-dev` hasn't run.
- **hc-client:** it is linker-signed ad-hoc without the hardened runtime (`flags=0x2(adhoc)`; the debug build
  carries only `get-task-allow`), and tccd's subject was the app. So the client needs nothing now. Bundling it under the runtime (F159/F160) must
  revisit this.
- **Docs:** ADR 0043 § 6, with Apple's *Hardened Runtime* and *Audio Input Entitlement* pages read 2026-12-18; an
  ADR 0032 risk-4 note; the F102 MB1 step; the batch B record.
- **Still open:** the MB1 rerun is human or live. Run `tccutil reset Microphone dev.handcuffs.app`, then a fresh
  `make app-dev`, then hold ⌃⌥V.

## 2026-12-18: FixtureApp AX roles fix (branch fix-fixture-ax-roles, on main 9ddec73; fixture only)
- **Found live in batch B (macOS 27.2):** `hc observe --app FixtureApp` showed Increment, Counter and Title as
  `unknown`, so the gate's label stage denied taps and puts on them (blocked F049 item 3, F057 B2/B3, F061 B1).
- **Cause (reproduced with a read-only AX dump of a launched fixture, no input posted):** the NSControl
  subclasses called `setAccessibilityElement(!opaque)` → AXUnknown inside the `NSViewRepresentable` host; with
  that removed, their `accessibilityChildren()` override made each control list itself as its own child.
- **Fix:** `FixtureButton` / `FixtureTextField` hide for `--opaque` only through the `isAccessibilityElement()`
  override; no `setAccessibilityElement`, no `accessibilityChildren` override. Now Increment `AXButton`
  (`AXPress`), Counter `AXStaticText` (value = count), Title `AXTextField` (settable `AXValue` and
  `AXSelectedTextRange`). Title's `setAccessibilityValue` now sets `stringValue` itself (NSTextField's own setter
  left it unchanged once Title had its real role). Tried and rejected first: wrapping the button in a plain
  container NSView, and `.accessibilityElement(children: .contain)` on the representable — both still AXUnknown.
  ELEMENTS.md "Roles under SwiftUI" (Apple doc links). New `ControlRoleScanTests` (red on the old sources).
- **Checked with AX only on our own fixture pid (no CGEvents):** AXPress → counter 0→1; `--lying-set` AXPress →
  success, counter stays 0; AXValue set on Title → "hc check"; `--lying-set` → success, Title stays empty;
  `--opaque` → none of the three in the tree; `--slow-ax=1000` → both value reads delayed ~1 s.
- **Open, not changed here (propose to planner / batch owner):**
  - `--lying-set` lies only on Title's `setAccessibilityValue` (documented). The client's insert writes
    `kAXSelectedText`, so an insert into Title under `--lying-set` will **verify**. F058 § 9 item 4 expects
    that, but batch-b.md 1.3 and F061 B1 expect `not done (no_effect)`. Either extend the lie to selected-text
    sets (a fixture behaviour change) or fix those batch expectations.
  - Pre-existing: under `--opaque` the Size picker's "Size" `AXStaticText` still shows in the tree (seen on main
    too), against ELEMENTS.md's "only the window … stay visible".
- **Follow-up (coordinator decision on open issue 1):** `--lying-set` now also lies on Title's
  `kAXSelectedText` and `kAXSelectedTextRange` sets (success reported, nothing changed), so batch-b 1.3 and F061
  B1 (`not done (no_effect)`) stay meaningful. F058 § 9 item 4 now expects `no_effect` too. Overriding those
  setters turned off NSTextField's own insert, so without the flag the fixture inserts through the field editor
  (starting editing first if needed). Checked with AX only on our own fixture: value "abcd", range (2,0), insert
  "XY" → "abXYcd", caret (4,0), result 0, both focused and unfocused; `--lying-set` → result 0, value and range
  unchanged. A debug `NSLog` that called the range getter inside the setter made AX return -25205
  (attribute unsupported) even though the insert worked; the shipped code has no such call. New scan test
  `lyingSetAlsoIgnoresSelectedTextWrites` (red on the previous source).
- **Follow-up: `--opaque` leak fixed (separate commit).** The Size Picker's built-in label stayed in the AX
  tree under `--opaque` (the container's `.accessibilityHidden` didn't reach it). The Picker now has an empty,
  hidden label (`.labelsHidden()`) and a plain `Text("Size")` draws it, which the container does hide. An empty
  label (not the catalog label) keeps the popup's AX description "Size"; with `.labelsHidden()` alone it read
  "Size, Size". Read-only AX dump: `--opaque` now shows only the hosting group, window buttons and title; normal
  mode is unchanged (static text "Size", `AXPopUpButton` `fx.size` "Size" = Medium). Scan test
  `sizePickerLabelCannotEscapeOpaque` (red on the old source). Note: the screen locked mid-check once, and AX
  then returned the app as its own child for every app; re-checked after unlock.

## 2026-12-18: Planner: F186 "search boxes aren't sends" added (docs only)
- **Trigger:** found live in the menu-bar app. "Open a new tab and search YouTube for lo-fi music" in Chrome
  planned put + `keys return`, and the label stage denied the Return ("Not allowed: press keys in (hidden)"). The
  human's decision is "Search boxes aren't sends".
- **Added F186** (phase 2, priority 1, safety; depends on F040, F038, F039, F137, F064):
  - A plain Return in a field whose AX role/subrole says search, or in a pinned Chrome/Safari address bar
    outside the web area, is navigation.
  - Everything else stays send, and so does any case with unknown facts, a modal, a secure field, modifiers or a
    non-http(s) scheme in the address bar.
  - It needs a protocol minor bump: elements gain `subrole` and `in_web`. Today the wire carries only the role,
    and NSSearchField reports AXTextField.
  - FixtureApp gains `fx.search` and `fx.web.search`.
  - Security review required.
- **Docs:** spec S-2a, plan § 4.2 paragraph, launch.md (slice row 1.11b, decision entry, open questions L20
  browser combo boxes and L21 Sends-on card).
- **Builder:** the Chrome/Safari address-bar AX facts come from a read-only probe; none are guessed in the
  feature. Until a browser is probed and pinned, its Return stays send.

2026-12-18 · coordinator decisions on F186 open questions: L20 — accept the strict rule (a combo box counts only with subrole AXSearchField; YouTube's in-page box stays a send; the demo searches via Chrome's address bar). L21 — with Sends on, behaviour is unchanged (the always-confirm send card stays for search Returns too). Human may override either.
## 2026-12-18: F069 character cursor overlay (built; contract Rev 2.1 8d5550c approved; awaiting evaluator + security review)
- **Client (ADR 0049).**
  - New `HCOverlay` target (HCProtocol only):
    - `OverlayModel`/`OverlayGeometry`: pure; at most 8 panels; `agt_session` clears; latched after a stop.
    - `OverlayPanel`: borderless non-activating `NSPanel`; never key or main; ignores mouse events; stays up
      while inactive; `.statusBar` level set after `isFloatingPanel`; Spaces/transient/ignoresCycle/full-screen
      aux; not an AX element.
    - `AgentCursorView`: our own disc-and-notch shape in the agent colour.
    - `PanelRenderer`: the only `orderFrontRegardless`.
    - `OverlayHost`: prepared on main inside the handlers factory, so the hello lists `overlay` only when
      started. It makes the client an `.accessory` app, installs the quit delegate and holds the App Nap
      activity `[.userInitiatedAllowingIdleSystemSleep, .latencyCritical]`.
  - `HCBridge.HCClient.park(with:)` holds the main thread in the AppKit loop.
  - Hide first: `StopLatch.onTrigger` observers (run outside the lock) and `SessionGuard.attach(first:)` at
    the top of stop/latched/disarmed. `afterRelease`/`afterDisarm` now append. `LiveArming` is untouched.
  - An own pid or bundle observe is refused with its own fixed line.
  - `ClientExit.quitEvent = 6`.
- **Brain.**
  - `OverlayState` keeps the cursor and the notice together.
  - `Session._deliver` attaches the cursor (target frame centre, else the focused row's) to `Dispatched.cursor`
    (`repr=False`).
  - `ActSender.deliver` awaits one overlay before it registers the result; a stop means no move.
  - Turn start and end each send a bounded (100 ms), shielded hide.
  - Client exit 6 → 15 "hc: stopped (the client helper was asked to quit)."
- **Deviations from the contract (for the evaluator):**
  - (a) The quit leaves with reason `.signal`, not `.exit`. The brain then hears `stop{signal}` before the
    close, so an app tree reports `stopped`, not `client_lost`. The exit code is still 6, and the brain's link
    maps 6 → 15 as a backup.
  - (b) `park(with:)` setter instead of a `park:` parameter. The trailing argument made swift-format re-indent
    all of ClientApp, and G9 scans `HCBridge.HCClient.main(handlers:` literally.
  - (c) The existing `attach(afterDisarm: { bringForward.abort() })` and electronProbe's `afterRelease` stay in
    ClientApp, because two existing scans pin that literal. `ClientWiring.overlay` is the new testable
    function, and `oneStopRunsEveryHook` wires the same three hooks.
  - (d) First hooks take no `StopReason` (`disarmed()` has none).
  - (e) The quit e2e is `tests/e2e/test_link_client_quit.py`, not `tests/unit/cli/…`, because it uses the e2e
    fake child.
  - (f) `test_action_paths_cursor` asserts `Dispatched.cursor` on every driver's acts. The write order is
    covered by `test_act_overlay_order.py`.
- **Flakes seen under load (about 60, other lanes building), unrelated, green on rerun:**
  - `test_claims.py::test_race_test_catches_a_non_atomic_registry`;
  - `test_parser.py::test_long_line_parses_fast` (timing).
- **Batch B:** B1–B12 per the contract (cursor over FixtureApp, clicks pass through, no focus change, Spaces/
  Stage Manager, hide on every stop, no TCC prompt, `pmset -g assertions`, App Nap, quit event, 20 starts).
- **Merge note:** `act_send.py` is shared with F061. F069 adds the `OverlaySender` attribute, the `move` line
  before `results.expect` and a one-line `_notice`. `session.py` gains one line in `_deliver`.
- **F069 follow-ups (2026-12-18):**
  - Merged main (F102 push-to-talk, F058) in `b744244`. ClientApp keeps both `VoiceWiring.stopHandler` and
    the overlay hooks. `ComposedStopTests` shows that one double Esc runs, in order: hide, mic closed before
    the key release, AX flag lease, bring-forward abort.
  - Security review CLEAR. The LOWs are done red then green:
    - L1: pending is compacted and bounded; `hideAll` replaces it.
    - L2: a session-end quit reason gets `.terminateLater`.
    - L4: `overlay.move` is capped at 50 ms.
  - L3 is batch B check B13 (non-US layout with automatic input-source switching).
- **F069 evaluator FAIL (tests bar), fixed red then green:**
  - M10a: a keys act at focus gets the focused row's centre through `Session._deliver`.
  - M20b and run_turn coverage: one turn-start hide before the first observe; the hide is the last overlay on
    done, error, stop and cancel. Rehearsal sends hides only, recorded in ADR 0049.
  - M23/M23b: static pins that `applicationShouldTerminate` delegates to `quitRequested(reason:)` and that
    the delegate is installed and retained; a `quitReason(from:)` seam tested with real Apple Event
    descriptors.
  - M7: `setActivationPolicy(.accessory)` with its return checked, pinned.
  - `parkChoice(started:)`, tested.
  - pty e2e `test_run_cli_overlay.py`; the § 8a p50 test; § 8b file names fixed; cuts recorded in ADR 0049.
  - LOWs: the capability closure is pinned in full; hard 2 s timeouts on the hanging tests; a Swift spawner
    guard; the quit has its own reason and line.
  - The guard's test polls now wait up to 10 s, and the burst bound is 10 ms per call (load-tolerant).

## 2026-12-20: Planner: human launch decisions (wow first, public preview, unsigned, smooth by default) — docs only
- **Source:** the human's decisions of 2026-12-20, relayed by the coordinator. Docs changed: `docs/spec.md`,
  `docs/plan.md`, `docs/launch.md`, `docs/features.json`, new ADR `docs/decisions/0055-smooth-by-default.md`
  (0051 and 0053 are reserved by the F185 and F153 branches, and 0052 may be).
- **New v1.0 order:** `docs/launch.md` § 2.0. (a) land F066, F185, F186, F153, then one batched live session
  "L" for F049, F050 (+F051), F053, F057, F058, F061, F062, F069, F074, F101, F102, F107, F154, F165, F179,
  F180. (b) wow path: F187 → F188; F067 → F068; F120 → F121; fix-f053-activation; F063; F189; F190;
  F140, F142, F143 → F141 → F144 → F145, F147, F148 → F149; F157; F106; F054 → F056 (planner addition). (c)
  installable: F158 → F159 → F160; F103 → F156; F111 (addition) → F152; F155; F166 (addition) → F167; F169;
  F171 (MIT); F178 (relaxed bar).
- **Deferred past launch** (notes say "DEFERRED past v1.0 (human 2026-12-20)"): F146, F181, F182, F184, F097,
  F091 beyond "again", F071, F073, F099, F100, F161–F164, F168, F070, F059, F170, F172, F173; F150 follows.
  F075–F083 and F122–F135 were already out (launch § 5) and got no new notes.
- **Smooth by default:** spec US-6, US-8, US-17, B-22, S-2, S-2a, S-3, S-4, S-4a, S-4b, S-5, S-6, S-10, § 6,
  § 7. New features: **F187** smooth confirmations (gate policy), **F188** Sends and Spends on behind one tap
  (money reading first), **F189** never ask twice within a task, **F190** "did X" line + Undo in the task bar.
- **Affected in-flight features (notes added):** F153 (pop-up only for one-tap classes; countdown unreachable),
  F186 (L21 reversed: search Return needs no tap in any profile, step 12 back to the parity wording), F185
  (approvals die with the replaced task), F066 (no change; F067 hand-offs stand). **Others noted:** F038,
  F040, F044, F045, F046, F047, F062, F063, F067, F068, F102, F108, F120, F121, F144, F157, F183. Test steps
  contradicted by the new behaviour: F038 steps 1–2, F045 step 1, F047's invariant wording, F108 step 2,
  F120 step 1, F186 step 12 (Sends-on card), F155 step 4, F160 step 2, F178 steps 2–3.
- **OPEN QUESTION for the human (L22, sends):** you chose "only money and deleting ask" (sends just run) and
  also "sending possible out of the box, with the one tap". The docs spec **Sends on by default, behind one
  tap**, as the single rule `always_confirm.send`, so switching sends to "just runs" is one rule entry plus its
  tests. Please confirm or flip.
- **Other open questions** (assumptions in place until answered; `docs/launch.md` § 0): L23 quit (one tap),
  L24 newline where it sends (one tap there), L25 non-English UIs (only language-independent signals tap),
  L26 voice transcripts act while the key is held (supersedes the F102 security L3 requirement), L27 README
  must say Privacy & Security → Open Anyway (Control-click Open is gone since macOS 15) and ship the stable
  self-signed identity so grants survive updates, L28 features in neither list (F051, F054/F056, F055, F060,
  F105, F111, F166), L29 no undo for non-text changes, L30 high-risk apps keep one tap, L31 brief wording.
- **Note for the human:** these decisions relax safety behaviour (fewer cards, one-click Live, voice without
  review). They are written as the human's decisions relayed by the coordinator; ADR 0055 stays "proposed"
  until F187 is built, so you can still change any row before the gate changes.
- **Process (launch § 6 rule 5):** one contract round for features touching neither input nor the gate;
  security review unchanged; live checks batched (batch L, then one sitting at the end of (b) and one at
  the end of (c)).
## 2026-12-18: F066 streaming dispatch (built; contract Rev 2 757f5f8 approved, contract security review CLEAR; awaiting evaluator + security review)

- **What:** `hc.session.turn_feed.TurnFeed` (new). A reader task streams the planner into `TurnStream` and queues
  each complete line at once. `run_once._turn` is the only consumer: it takes lines in order, one at a time,
  through the unchanged path (stop check → parse → `to_action` → `Session.submit` → settle → card →
  `_ended`). ADR 0054.
- **Failures:** a stream failure ends the turn after the lines that ran, with fixed `after {n}` lines
  (`run_text.ended_after`). With n = 0 the old lines are kept byte for byte.
- **Contract security LOWs folded in:**
  - L1: `End.refused` is told by comparing with our adapters' `STOPPED` text, never kept. It has its own
    fixed line and a `turn_end` JSON record (ids, kind, count). **Deviation to review:** I put the record in
    the run's JSON record stream, not `OutcomeLog`. `OutcomeLog` is step-scoped and outside this lane.
  - L3: the reader gets the ledger and a cost callable, never the Session. `getattr`, `__import__`,
    `eval`, `exec` and the like are banned.
  - L4: the close wait uses `asyncio.wait`, never `wait_for`.
  - L5: a done-callback retrieves the reader's result.
  - L6: the ADR 0054 paragraph on why dropping the rest is safe.
- **Builder's mutation pass** (isolated copy): contract mutants 1–27 plus M28 (blank filter `strip()`
  instead of `strip(" \t")`) are all killed.
  - The first pass had survivors: 6, 19, 24, 27, and 11 (a stale `.pyc` artefact).
  - 19 and 24 were mis-written mutants, and 24 and 27 were masked by redundant clearing in `_finish`.
  - Now `next()` is the one place the failure-first ordering lives, and `aclose` is the one sync ledger
    close for an early end.
- **L3 numbers:**
  - hand-off p95 ≤ 2 ms (timing test green);
  - three-line Rehearsal `run_turn` p50: main 1.42/1.45 ms, f066 1.34/1.37 ms, so no regression.
- **Amended existing tests** (each has an `F066` comment):
  - test_run_turn (provider error, truncated and conflicting resend now fail before the first newline);
  - test_run_cost (three cases use a partial line);
  - test_run_turn_safety canary;
  - e2e test_run_cli (provider error; the SIGINT provider sends a partial line);
  - e2e test_run_cli_stop (`Streaming` sends a partial line);
  - redteam RT17/RT18 (partial line only);
  - F034's test_run_turn_stop step 1: lines 1–3 may run; nothing of lines 4 on, no act, pulls 3–19;
  - test_run_cost/test_vision_and_warnings: the vision monkeypatch now targets `turn_feed.stream_turn`.
- **Guardrail registry:** agent sites `run_once._feed` (was `_collect`) and `run_once._parse_span`.
- **Not mine to edit:** `run_cost.py`'s docstring still says "`_collect`'s `finally`". Fix it the next
  time that file is touched.
- **Hand-offs:**
  - `plan_stale` between lines → F067 (REQUIRED note on main `3c12d37`);
  - security L2 (refusal is terminal) → F067 (coordinator).
- **Batch B:** SB1–SB3 per the contract § 8.
- **F066 build security review (CLEAR), LOWs done red then green:**
  - L1: F034's stop test pins the planned line numbers to {1, 2, 3}, each once.
  - L2: new e2e `test_a_stop_after_one_line_ran_gives_no_event_for_line_2`. One complete line runs, the wire
    stop lands, then line 2 is released and gets no event.
  - L3: `aclose` prices an abandoned reader in a `finally` around the bounded wait, so a cancelled `aclose`
    still records the cost once.
  - L1 and L2 pin behaviour that already held (green on arrival); L3 was red.
- **F066 evaluator FAIL on b91dd3f (two surviving mutants), tests-only fix:**
  - M8: `test_the_char_cap` now queues exactly 262,144 content chars (4 × 64 KiB lines, each at TurnStream's
    per-line cap) and expects OK, then 262,145 and expects STREAM. `> MAX + 1` and `>= MAX` are both killed.
  - M11: `test_a_parse_error_is_not_counted_as_a_line_that_ran` sends `tap e8`, then `blorp`, then a
    provider failure, and expects `ended_after('provider', 1)`. Counting the parse-error line is killed.
  - All three checked on an isolated copy.
- **LOWs folded in:**
  - red-team RT17b (a gated Send line completed before a cut is held as confirm_must, and nothing is sent);
  - RT17 and RT18 renamed so they no longer say "discards the whole turn";
  - the `run_cost.py` docstring no longer mentions `_collect`;
  - ADR 0054 records that the `collections` and `*_events` STOPPED imports are accepted.
## 2026-12-18: F185 contract Rev 2 (branch f185; evaluator REVISE on b0f59ca, 17 items; security review flagged)
- **Contract:** docs/sprints/F185.md, Rev 1 + Rev 2 (R1–R17, invariants I14–I16, mutants 26–37). ADR 0051 is reserved
  and gets written during the build.
- **Coordinator choices recorded:**
  - a failed up on cancel → global stop (`task_cancelled.failed`);
  - the client's `cancel(agent:)` is the single owner of A's hold (the brain suppresses its turn-end `bring_back`);
  - the replace gesture is forgiven within the 3 s stop grace (home is restored when the target is still front).
- **Bookkeeping:**
  - F185 stays `passes: false` until batch B. **MB5** (Live replacement in FixtureApp) needs F120 and is recorded in
    F120's notes.
  - **T-J1** (journal entry of a replaced insert stays `uncertain`) is recorded in F062's notes.
- **Proposed spec amendment for the planner (L18; must be in spec.md before F185 closes):**
  - **§ 4.4 (behaviour):** "A new task (typed or a final voice transcript) submitted while the agent's task is queued
    or running replaces it. The running task is cancelled at once: its planner stream, pending steps and
    confirmations end; an act already inside the client finishes only if it is a single atomic write; held keys are
    released; and a bring-forward hold ends. The old task is reported 'stopped (replaced)'. The new task starts only
    after the client confirms the cancel. Pressing push-to-talk alone never cancels anything; an empty or refused
    submission never cancels anything."
  - **§ 5 (safety):** "A replacement is a task cancel, not a stop. Live stays on, but every ticket, confirmation,
    grant, claim and hold of the old task dies with it, and the client refuses the old task's acts by task epoch. If
    the cancel can't be confirmed in time, or leaves input held, it becomes the global stop. Double-Esc and the Stop
    button still end everything, including Live (S-6, S-7 unchanged)." F180's busy rule ("submit disabled while
    working") is replaced by the replace rule.

## 2026-12-18: F185 built (branch f185, on main 3dfda0f; pending evaluator + security review)
- **Contract:** docs/sprints/F185.md (Rev 1, Rev 2, Rev 2.1, build notes), evaluator-approved. ADR 0051. plan § 3
  (two types), § 4.4 (`replace` span), § 5.3 (the replacement paragraph). ADR 0036 / 0043 superseded in part.
- **Protocol:** lockstep minor 9 (v1.9) after F062's 8, renumber rule as F062 R1; `task_seq` on `act` /
  `bring_forward` (MAC), `task_cancel` / `task_cancelled`, refusal `replaced`. App channel 1.3: `result.reason`
  `replaced` (only with `stopped`; first merge wins with F153 / F109).
- **Slices (red then green):** protocol (minor bump isolated; wire types), app (SubmitRule `.replace`, the bar's
  bounded `replacing` list, "Stop and send", push-to-talk press opens the mic while working), client (TaskFence,
  TaskCancelHandler, `HeldLedger.release(agent:)`, ActChecks row 4b + `held(for:)`, BringForwardService fence and
  `cancel(agent:)`, HCReach per-request `cancelled`), brain (TaskScope, AppTasks replace + serve loop, app_turn,
  task_handoff, task_seq into tickets, ActSender.watch, no turn-end bring_back after a replace).
- **Deviations from the contract:**
  - The hand-off lives in `hc/session/task_handoff.py`, not `hc/cli/` (plan § 2.1: cli may not import wire).
    G-R2 names that file.
  - The tree-wide gen floor carry (Rev 2 R4, optional) is not built: each task gets a fresh `GenFloor`, whose
    drain plus the client's queue order (ack after earlier observes) is what I14 rests on. A shared floor broke
    every fake client that reuses the fixture's gen.
  - The brain's no-cancel check is `check_task` plus "something besides whitespace and control/format
    characters" (a control-only text never cancels), slightly stricter than the contract's `check_task`.
  - Step 9 in Rehearsal: a turn's lines come out together once its stream ends (B-14), so a task replaced while
    running has shown no would-do lines; the e2e checks A's `stopped/replaced` before B's lines; the line order
    with A's lines is the app's test (TaskReplaceBarTests) and the serve-loop test.
  - App: a host-refused replacement puts the replaced task back as pending (never loses the running task).
  - Client: the red commit needs the green commit's APIs to compile; `TaskCancelHandler` holds the ledger so
    G-R1 can scan that `release(agent:)` is only called there.
- **Batch B (human, FixtureApp only):** Rehearsal MB1–MB4 and MB6 now (contract § 10, MB1 expects home restored
  per Rev 2 R12); **MB5 (Live) after F120** (recorded in F120's notes). F185 stays `passes: false` until then.
- **Still open:** the planner's L18 spec amendment (text proposed above) before F185 closes.

## 2026-12-20 — fix-live-sitting3 (batch B sitting 3 bugs)
- **FixtureApp presses denied `label.unknown`:** the bundle declared no localization, so F179's reader gave nil.
  `Support/FixtureApp-Info.plist` now has `CFBundleDevelopmentRegion=en` and `CFBundleLocalizations=[en]`;
  `FixtureBundleLanguageTests` (HCClientTests) builds the bundle as `make-fixture-app.sh` does and reads it with
  `RealLanguageFacts` → "en". The label stage's fail-closed rule is unchanged. ElectronLike left alone (Electron
  reports nil by design, ADR 0031). Rebuild FixtureApp (`app/Support/make-fixture-app.sh`) and relaunch it before
  the next sitting.
- **Second put of a turn `refused (focus_changed)`:** the first put marks the turn's focus stale, so the second
  ticket had `focus_fp: null`; the client refuses any insert without one. ADR 0056: a put's focus is re-bound
  from its own step check's fresh observation, only when the one focused element there is the put's judged
  target, for that action id only; `focused()` and keys unchanged. Fake-client repro:
  `tests/e2e/test_run_cli_live_two_puts.py`.
- **Denied-only `hc run` exits 0:** neither spec.md nor plan.md has an exit-code table, so left as is. Proposal
  for the planner: the code's own table has exit 11 for a client refusal, a declined card and `no_effect`,
  but 0 when the gate denied every step; decide whether a run whose every step was denied should be 11.
- **TextEdit `denied:` line shows typed text, FixtureApp's hide it:** one rule, not two. Every dispatcher line
  redacts typed text by the decision's rule ids; FixtureApp's unknown language added
  `always_confirm.non_english_field` (redacting). With FixtureApp now "en" its lines show text like TextEdit's.
  Pinned by `tests/unit/act/test_redaction_parity.py`. Whether typed text should be hidden on every line is a
  policy question for the planner/human (not changed).
## 2026-12-18: F153 confirmation pop-up v1 built (branch f153; contract Rev 2.1 b75c246 approved; ADR 0053; pending evaluator + security review)
- **Stands in for F112** (launch.md L10). Contract docs/sprints/F153.md (Rev 1 a500e0a, Rev 2 136c6d1, Rev 2.1
  b75c246, build notes). ADR 0053. spec S-5, plan § 2.1 (app may import session) and § 5.4, ADR 0049 consequence.
- **App channel 1.3** (first merge wins with F185, which also claims 1.3; whichever lands second renumbers,
  CHANGELOG and header only): `confirm_show` / `confirm_close`, `confirm_view` / `confirm_reply`, result reasons
  `declined` / `confirm_timeout`. Widens the free-text exception (untrusted card fields, escaped, display only).
- **Brain:** `hc.app.prompter.AppPrompter` (typed `PanelAnswer` through the one judge; reply rules r6 > r5 > r1 >
  r2 > r3 > r4; heads-up hidden once never goes ahead), `hc.app.confirm_card`, `hc.app.confirm_messages`,
  `hc.app.confirm_tier.pop_up_tier`; `LiveConfirm(tier=, on_end=)`, `NullHold`, `must_only`; one queue per app
  task (`StopSwitch.unregister_queue`); `AppTreePrompter` removed; `Tree.live` / `Tree.act_sender` are F120's
  literal seams (G-C6). Rehearsal would-ask steps count as planned.
- **App:** `AppChannelConfirm`, `CardText`, `ConfirmCardModel` (arming 0.6 s, epochs, one reply, must expiry),
  `ConfirmClick` (origin pid 0 + HID state, assistive facts, ClickGate, placement under the pointer),
  `ConfirmDriver`, `ConfirmText`; HCAppUI `ConfirmPanel` (borderless non-activating, never key, `.statusBar + 1`),
  `ConfirmButton` (a view: mouse-down/up only, no AX press), `ConfirmRenderer`; HCMenuBar `ConfirmWiring`;
  `SubmitRule(cardUp:)` ("Answer the confirmation first."); `hc-card-check` (batch B only, never bundled).
- **Production reachability:** none until F120 (app trees are Rehearsal; the seams return False/None). F120
  hand-offs: replace the two seams, teach the progress feed Live records (today a Live tree's act result reads
  `failed/internal`), add the card frame to the self-window check, carry C7. L19's voice demo needs F120 too.
- **Merge with F185:** the card-up refusal comes before F185's replace rule in `SubmitRule`; whichever lands second
  adds `scope.register_queue` / `unregister_queue` and replaces F185's "no queue in an app tree" test with T4b.
- **Batch B (human present; FixtureApp and `swift run hc-card-check` only; nothing posted to real apps):**
  - **C1:** FixtureApp frontmost, `cd app && swift run hc-card-check`: card top right of the pointer's screen,
    above everything but menus; `lsappinfo front` stays FixtureApp; typing still lands in FixtureApp;
    `shown_ms` ≤ 250 ms p95 over 10 runs.
  - **C2:** click Yes under 0.6 s: nothing (`accepted=false`); after 0.6 s: `accepted=true`, `reply=yes`. Record
    `origin_pid`, `state_id`, `user_data`, `subtype`. FixtureApp still frontmost and key.
  - **C3:** `--heads-up`: Now works after arming; Cancel works.
  - **C4:** a scratch `handcuffs-spike` poster outside the repo (never committed) clicks Yes: (a) default
    `CGEventPost`; (b) HID-state source, field 41 = 0, posted at the HID tap; (c) `postToPid` to the card with the
    same. All must print `accepted=false`. **If (b) or (c) is accepted: F153 is blocked, escalate to the human.**
  - **C5:** VoiceOver VO-Space on Yes → nothing. **C5b:** Voice Control "click Yes", Switch Control, Mouse Keys,
    dwell click → each `accepted=false`; record the facts. Any accepted → residual for the human (ADR 0053).
  - **C6:** `--hostile`: the fake "Action:" text and bidi only inside the box; trusted lines intact; 3000 lines
    scroll; marks capped.
  - **C7 (after F120, carried to its batch):** Live app tree, "quit FixtureApp" → card → No → still running →
    again → Yes → quits; Esc Esc with a card up → gone at once (≤ 300 ms p95 over 10), result Stopped.
- **Checks (load average 150–420 from other lanes):** `make lint` exit 0. Python: 13039 passed + 86 timing passed.
  Swift: every F153 suite and the package guardrails pass. HCClientTests wall-clock concurrency tests
  (`GuardTests.suppressedBrainHeartbeatsStopReleaseAndExit`, `GuardTests.everythingAtOnceReleasesOnceAndExitsOnce`,
  `HoldSlotTests.abortVsReleaseOneActivation`, `StopTapReviewTests.anIsLiveThatTakesAnotherLockCannotDeadlockAPoll`)
  timed out under that load and pass alone (28/28); F153 touches no HCClient code. Seen at baseline too:
  `ModelSetupModelTests.liveBeginningDuringASavePostponesTheReload` (F154).
- **2026-12-20 security fix (a2343f4) and evaluator item:** the MEDIUM (a held press from card A answered card B:
  per-card arm epochs) is fixed red then green: epochs strictly increase for the model's life, and every
  button's recorded mouse-down is forgotten on layout and hide. LOWs: single clicks only, tree-wide retired ids,
  a bundle scan for `hc-*` tools; three LOWs to the backlog. Evaluator FAIL item F138 (b): launch-line tests
  (brain and Swift) plus its LOWs. Contract "Security review fix" section.

## 2026-12-21 — F106 built (stable self-signed dev signing identity; pending evaluator + security review)
- **Read first, before any batch B list that says `make app-dev`:** the committed signing mode is now
  `self-signed:handcuffs dev`. A human runs `make sign-identity` **once**, in Terminal at the Mac, before the next
  `make app-dev`. Until then `make app-dev` stops at preflight (in about a second, before the swift build). Builder
  worktrees build with `HC_SIGNING_MODE=adhoc make app-dev`. Every existing TCC grant for handcuffs-dev resets
  **once** (it belonged to the ad hoc DR). After that, grants survive rebuilds.
- **Contract:** docs/sprints/F106.md Rev 2.1. Evaluator and security reviewer both said REVISE on Rev 1 and APPROVE
  on Rev 2; the security reviewer's N1–N3 LOWs are folded in as Rev 2.1. ADR 0057 (renumber at merge if
  F063/F067 took it).
- **Built:**
  - `app/Support/signing-lib.sh`: mode, name and bundle-id rules; the exact-name identity resolver; tool-path
    refusals; the DR reader.
  - `sign.sh`: signs by SHA-1 with `--keychain`. Self-signed builds check the DR, runtime and entitlements after
    signing. Adds `--preflight`.
  - `sign-check.sh` with `make sign-check`, and `make-dev-identity.sh` with `make sign-identity`.
  - `make-menubar-app.sh` unsets the test overrides and preflights before the swift build.
  - The key-material guardrail and `.gitignore` entries.
- **Probe (and an incident):** to check codesign's default DR for a self-signed leaf, the builder used a throwaway
  keychain file in the session scratchpad, never on the search list and deleted afterwards.
  - The DR is `identifier "<id>" and certificate leaf = H"<sha1>"`, identical for two different executables.
  - Untrusted certificates sign and verify fine.
  - One step locked that keychain and ran codesign under a timeout. That **put a password dialog on the human's
    screen**, which the human cancelled.
  - Lesson: never run keychain commands in a build session, even against a scratch keychain. Use fakes. ADR 0057
    records the result.
- **Batch B (human):** contract § 4. B1: `make sign-identity`, `make app-dev`, `make sign-check`, launch the app,
  rebuild, `make sign-check` again, and record both `designated:` lines in F106 notes. B2: the grants survive a
  rebuild. B3: a second `make sign-identity` is a no-op.
## 2026-12-18: F186 contract Rev 2 (evaluator REVISE on def35c7; notes for the planner)
- Contract `docs/sprints/F186.md` Rev 2. A browser-native search field also needs an http(s)/plain value. An
  in-page search field (`in_web` true) always gets `always_confirm.uncertain` (coordinator choice), so it is
  never a silent allow. ADR 0052 residuals: command launchers (Raycast, Alfred, Open Quickly) and the
  address bar's default match (bookmarks, keyword search).
- **For the planner:** amend F186 test step 12 (and step 2's "adds no always_confirm.send"). Under L21 (Sends-on
  unchanged), a search Return is allowed with Sends off and keeps today's `always_confirm.send` card with Sends
  on, so the "same outcome with Sends on and off" row holds under Sends off only.
- **For the planner (coordinator decision):** a Return planned in the same turn as the `put` is judged with a
  stale focus and stays send under F186. The demo path is F068's turn loop (Return in a fresh turn, parity
  kept), not one-key focus adoption after a put.
- **Proposed feature (planner decides):** a launcher denylist (bundle ids where a search Return stays send).

## 2026-12-21: F120 Live switch in the app built (branch worktree-agent-ac09447305fa5437b; pending full evaluation + security review)
- **Contract:** docs/sprints/F120.md (eb95202), one evaluator round (REVISE: 2 HIGH, 3 MEDIUM, 7 LOW, all folded in
  as Rev 1, c6b65f0), build notes and follow-ups at the end. ADR 0058 (0057 was F106's). App channel 1.5.
- **Red tests** 6d45b9c; green 77ee65b; merged main (F153) 202bb95 and replaced its two seams; lint fixes after.
- **What Live in the app is now:** the menu's "Live switch…" opens a never-key panel; one gated click (HID-made
  mouse-down + mouse-up on the switch, source pid 0, HID state, no user data or subtype, tree ready; the first time
  behind one explanation) gives a `LiveGrant`; `SessionHost.goLive` stops the Rehearsal tree and the next spawn
  carries `HC_APP_LIVE=1`; `hc session` pops it and arms once through F036's path. Live ends with the tree (stop,
  quit, crash, lost client, tap loss); a replacement keeps it. Every other spawn is Rehearsal; only "explanation
  seen" is stored.
- **REQUIRED notes covered:** F185-SEC L2 (one GenFloor per tree); F153 hand-offs (Tree seams replaced, progress
  feed learns Live records → result done/partial/failed; card frame: no coordinate click exists, pinned by a
  client guardrail); F180 (agent keys equal to bar/PTT presets already refused by F064; the bar never holds the
  keyboard while Live acts); S-7 (client row 9b: no input while a user key or button is down, bounded wait);
  unhealthy tap → switch disabled with the reason (`state.live_block`).
- **Open for the human:** ADR 0058 residual (another local process can spawn `hc session` Live-capable: needs
  local code execution and its own TCC grants, same class as ADR 0030's pty residual); L26 / F102 L3 (voice acts
  without review) still the planner's assumption.
- **Batch B (human, FixtureApp):** F120 L1–L7 (contract § 3 + Rev 1: L4b secure entry note, L6b hotkey during
  typing), F185 MB5 (Live replacement by push-to-talk), F153 C7. F120, F185 and F153 stay `passes: false` until then.
## 2026-12-21: F187 smooth confirmations built (branch f187 from f186; pending evaluator + security review)
- **Contract** docs/sprints/F187.md (short form; no review round, coordinator 2026-12-21: the human wants it
  today). ADR 0055 is the design. Red tests committed first.
- **Built:** `rules/confirm.toml` + `hc.safety.confirm_rules` (the one send rule `always_confirm.send`, `tap`;
  the line-break editor allowlist and browser developer-tools pins). `AlwaysConfirmStage` asks only for the
  one-tap classes; newline-in-editor, non-English, uncertain and search Returns just run with `note:<rule id>`
  reasons (the gate copies notes onto every decision; the dispatcher still redacts typed text for
  `note:always_confirm.non_english_field`). Unreadable facts (unresolved target, resolver error, unknown verb,
  oversized, bidi in label/near/value/item, field labels for put) are `name_floor.unknown/oversized`.
  Unplaced keys are `always_confirm.delete` with reason `keys:unplaced`. Hard-deny gains `deny.credential`,
  `deny.unparseable_keys` and `deny.self` by pid (`GateContext.self_pids`). Grant: unnamed controls in a modal
  (`grant:unnamed`). Risk: `risk.reversible_change` and `risk.unsure` are notes, their tables optional;
  terminals, code editors and IDEs are high-risk (loader floor). `RiskModelStage` runs last and only after a
  card (`only_after_card`). F186's L21 send card (`keeps_send_card`) removed. Heads-up code unchanged and
  unreachable from the default gate (the action-path guardrail re-injects it to keep it exercised).
- **Deviations:** (D5) no browser has probe-pinned developer-tools facts, so a line break in a web text area
  taps until batch B1; a web text area outside a known browser (Electron chat apps) taps. (D6) the model's
  `ask` adds `risk.model_ask` to an existing card. (D11) nothing fills `self_pids` until F120. (D7) bundle ids
  other than Terminal and Cursor are vendor-published, checked in B2.
- **Batch B (read-only):** B1 probe Chrome DevTools console and Safari Web Inspector AX facts and pin them;
  B2 check the D7 bundle ids against installed Info.plists; B3 menu-bar app Rehearsal: "archive this message"
  in Mail and a press in Chrome show "would do", not a card.
- **F188** is next (Sends and Spends on by default; money reading → `always_confirm.spend`).
## 2026-12-21: F063 undo command built (branch f063; pending the coordinator's evaluation + security review)
- **Contract:** docs/sprints/F063.md, Rev 1 + Rev 2 (V1–V18), evaluator APPROVE on Rev 2 (one review round;
  non-blocking notes folded into tests). ADR 0059 (was 0057 before the merge). Plan § 4.5 and ADR 0048 § 5 updated.
- **Built:** `hc/act/undo.py` (pick, re-verify, re-read, recheck, settle; the only builder of the undo's
  `put … at range`), journal statuses `undone`/`blocked` + `candidate`/`find`/`mark` + P1 (keys block undo of
  their app instance's applied/pending entries), `hc/session/undo_step.py` (`undo_last` through
  `Session.submit`), `undo_text.py`, `undo_offer.py` (the `hc run --live` offer: type `undo`), protocol
  v1.11 (renumbered at merge; F186 holds v1.10) `replace_range.expect`, client `TextRestore.swift`, redacted `ActArgs` descriptions. The pre-undo
  guard (`PreUndoTypingStage`, `deny.live_typing_no_undo`) is deleted.
- **Deviations:** the registered undo caller is `undo_step._undo` (not `undo_last`), with its step re-observe
  as an inner function (keeps tests/guardrails/action_paths.py ≤ 400 lines); the redaction-parity test's Live
  deny is a stop (`deny.stopped`), not `deny.not_allowed`; the stop-during-offer e2e is covered by the unit
  cancel tests (the offer runs under `run_tracked`), not a separate e2e; the old `test_pre_undo.py` deletion
  landed in the protocol-bump commit; four null-target expectations moved to tests/contract/undo_expectations.py
  (size limit).
- **Shims to remove at gardening:** `tests/unit/safety/stage_support.py` `stages_without_pre_undo()` /
  `lift_pre_undo_guard()` are no-ops kept so in-flight branches (F186/F187) merge; remove them and their callers.
- **Proposals (planner):** narrow P1 to the gate's `keys:type:`/`keys:delete:` reasons; F190/F120 must move the
  journal to the app tree (today `Session.aclose` clears it per task) and may need an undo-only fingerprint
  tolerance (UB3).
- **Batch B (human, Live; FixtureApp by default):** UB1 insert then `undo` → field restored byte-exact, bold
  kept; UB2 edit inside / before the insert before answering → `can't undo: … changed`, untouched; UB3 TextEdit
  scratch doc (guard gone): typed, then `undo` (record if `field_gone` from title/frame fingerprint drift; safe,
  not a blocker); UB4 two puts, `undo` twice → LIFO, then no offer; UB5 type then `tab` → no offer, the
  `blocked` line; UB6 Esc Esc while the offer waits → exit 15, nothing changed; UB7 click away before `undo` →
  `not undone`, untouched; UB8 canary absent from App Support, run dir, client log, TMPDIR; UB9 FixtureApp
  parked (brought forward and sent home) → `can't undo: the app isn't on screen`.


## 2026-12-21: F067 failure handling (branch f067; contract Rev 2 approved by the evaluator; awaiting the end evaluation + security review)
- **What:** a failed, unverifiable or `refused` expired/busy step, a card that ended without a Yes (no, timeout,
  other input) or a step refused `deny.plan_stale` drops the rest of the turn (queued and still-streaming lines),
  re-observes and re-plans with one fixed note (F061's `failure_note`, a new `declined_note`, F050's note). At
  most 2 retries per step ("same step" = the run's verified count hasn't grown); the 3rd prints a fixed
  `paused` line and record, exit 11. Interim bound: 10 planner turns per run. ADR 0060; plan § 5.1 step 6.
- **Terminal, unchanged:** other refusals (incl. `focus_changed`/`wrong_app`: the user taking over),
  `no_answer`, an unbound or inconsistent `verified`, anything unmatched, a card's "couldn't confirm safely",
  every stream failure. A provider refusal is never re-planned, even one that ended the stream while a failing
  line's act was in flight (security L2 from F066). A stop or a replacement wins over every re-plan and pause.
- **plan_stale between lines (F066 REQUIRED note):** in armed Live, an act step after the turn's first sent
  step, or after a wait (incl. the re-check after a Yes), compares the step observation with the turn's; only
  a structural change (window title or net row count; value/label/position edits are balanced fingerprint
  pairs per ADR 0008) asks the check (heuristic → routed model → default `stale`). `stale` refuses before the
  gate. Offline cost: one extra planner turn per structural change.
- **Hand-offs:** F068 note added (paused → real ask with resume, app channel included; replaces the 10-turn
  bound; `deny.focus_moved` still says "Re-planning" but ends the run). F189 builds never-ask-twice on these
  re-plans (until then a re-planned identical confirm action shows a new card).
- **Batch B (human, FixtureApp, Live), with F061's:** FB1 `--lying-set` put → "step 1 didn't work; looking
  again (1 of 2)" … paused after 3; FB2 a one-tap card answered `n` → the planner re-plans without it; FB3 a
  tap that opens a sheet mid-turn, then a planned tap on the old screen → `deny.plan_stale`, re-plan from the
  sheet. F067 stays `passes: false` until then.
- **Backlog LOW (proposal):** `deny.focus_moved`'s line promises a re-plan it doesn't do (F179 text; F068).
- **Resumed 2026-12-21:** merged main (67 commits) into f067; ADR renumbered 0057 → 0060 (F106, F120, F063 took 0057,
  0058, 0059). Main's F153 pop-up tests that expected a declined card to end the run now expect a re-plan (app-tree
  e2e plans with `e2e.support.FreshOnly`); main's `CancelReason.REPLACED` stays terminal (pinned). Build notes
  in docs/sprints/F067.md ("Build resumed"). Next: end evaluation + security review, then batch B.
- **Fix round 2026-12-21 (end evaluation PASS; security review PASS with one MEDIUM blocking the merge):**
  MEDIUM fixed: a declined one-tap card (send, spend, delete, quit, grant, name floor; fails closed) pauses
  the run (paused line + record, exit 11) instead of re-planning, so an injected "Escape, then Send again"
  loop never gets a second card (before: verified progress reset the per-step count, up to 10 cards). A
  declined risk-only card still re-plans, with a sticky per-run decline count (3rd pauses). LOW fixed: a
  timed-out card pauses. Evaluator LOWs M17, M19, X2 have tests. New redteam `test_rt_decline_sticky.py`.
  ADR 0060 § 3 records why pause beats "refuse the matching re-planned action". Build notes: docs/sprints/
  F067.md "Security fix round". Next: security re-check of the fix, then merge; batch B FB2 now expects the
  paused line.

## 2026-12-21: F063 and F067 merged (coordinator)
- **F063 undo command** merged. Evaluator delta re-check PASS (all 4 MEDIUMs + the LOW mutant-proven), security review PASS (3 LOWs → backlog). Live typing outside FixtureApp is no longer blocked (`deny.live_typing_no_undo` removed). Stays `passes: false` until batch B UB1–UB9 (human).
- **F067 failure handling** merged (55761797). Evaluator PASS (28/31 mutants), security PASS after one fix round: a declined one-tap card (always_confirm.* / name_floor.*) or a timed-out card pauses the run (exit 11, "step N was not approved; paused"); declines of risk-only cards re-plan with a sticky per-run count (third pauses). Behaviour change: since F187 nearly every card is one-tap, so No now ends the task. ADR 0060. Stays `passes: false` until batch B FB1–FB3.
- Main after both merges: make lint 0; make test 14820 passed + 95 timing, Swift green.
- **Session notes (coordinator):** disk filled twice (ENOSPC) with ~7 agents; the human's data volume is ~98% full. Cleared rebuildable worktree `app/.build`, pytest temps and (human-approved) pip/uv/python/playwright/updater caches; heavy jobs capped at 3. A network outage killed all agents once; resumed.
- **Human decisions today:** any app (ADR 0061, F191–F193); voice does almost everything (gap plan F194–F198, launch.md § 2.0 b2); closing tabs/windows just runs (L37); music through the music app, F197 dropped (L38); sends ask once in every language including icon-only send buttons (F188 security fix round).
- **In flight:** F188 security fix round (send words, pay words for ~14 more locales, English money verbs, script folding); fix-planner-prose rework (evaluator FAIL: keep action-shaped lines visible); fix-f053-activation needs 3 tests (evaluator S8/S10/S19); F194 and F191 contract reviews.
## 2026-12-21: fix-planner-prose (branch fix-planner-prose; not merged, pending evaluator + security review)
- **Bug (live, claude-sonnet-5-5 via anthropic, "open youtube in chrome"):** the planner's answer mixed prose
  ("Chrome is already open, so I'll…", "Actually, I'll write the actions directly.") and fake tool-call markup
  (`<invoke>`, `</invoke>`) with its action lines; each printed a parse error (9 of 15 lines in one app run).
  Parse errors are only printed, never sent back to the model (no NOTE), so they cost tokens and latency only.
- **Format (docs checked 2026-12-21, claude-api skill reference; Messages API
  https://platform.claude.com/docs/en/api/messages, `anthropic-version` 2023-06-01 as pinned):** assistant
  prefill returns a 400 on Sonnet 5.5 and every 4.6+ model, so it is not an option; stop sequences can't stop
  prose; structured outputs would end line-by-line streaming. Chosen: the smallest change, an `OUTPUT` section
  that closes the system prompt (action lines only, first line an action, no prose, no markdown/XML/tool-call
  markup, "you have no tools", `say` for messages). The RULES line "Write only action lines…" moved there.
  The action grammar, the DATA/UNTRUSTED rules (byte-identical, now pinned by a test) and the confirmation rule
  are unchanged; no personality. Golden `tests/golden/planner_prompt.txt` regenerated deliberately.
- **Quiet drop:** `hc.lang.prose.is_prose` is asked only about a line that failed to parse. Prose = its first
  Latin word is not a planner verb (any case) and either something precedes it (markup, bullet, fence) or it
  isn't all lowercase; a line with no Latin word is prose. Such a line never runs, never ends the turn, prints
  nothing and gets a `parse` span with the new outcome `skipped` (the count). Action-shaped bad lines
  (`tapp e8`, `click e8`, `Tap e8 e9`, `- tap e8`, `Done.`, `put e8 youtube.com`) stay ParseErrors and print.
  `hc.lang.parser.VERB_WORDS` exports the planner verbs.
- **Deviations:** none from the grammar. A prose-only answer now ends the turn with exit 0 and no lines printed
  (before: the same, plus parse errors).
- **Not fixed, for the evaluator/human:** "the planner failed mid-answer" is `End.PROVIDER` (a ProviderError),
  not a parse problem: prose can't cause it. Two likely causes worth a probe: (a) `MAX_OUTPUT_TOKENS = 1024`
  while Sonnet 5.5 runs adaptive thinking by default and thinking counts toward `max_tokens` (that one shows as
  "cut off (output limit)"); (b) a `tool_use`/`pause_turn` stop reason, which `anthropic_events` treats as an
  error. Proposed: log the closed stop-reason name on the error span and size `max_tokens` for thinking.
- **Proposed live check (batch, Rehearsal first):** menu-bar app, Chrome target, "open youtube in chrome" with
  claude-sonnet-5-5 ×5: no `parse error` lines for prose, the timing log's `parse` spans show `skipped` counts
  (expect 0 with the new OUTPUT section), every action line runs; then once in Live on the human's go.
- **Rework round 1 (evaluator FAIL: 2 MEDIUM, 3 LOW; security PASS):** main (F063, F067) merged in first.
  `is_prose` narrowed: the text is NFKC-normalised, format characters (ZWSP, BOM) removed and Unicode
  whitespace stripped; a line stays a visible ParseError when a token is an element ref (`e8`, Cyrillic `е`
  too), it holds a double-quoted string (straight or curly), it starts with a lowercase Latin word, or its first
  word (after bullets, numbering, backticks and `>`, casefolded) is a planner verb, a common action word (click,
  press, type, enter, select, choose, open, scroll, swipe, drag, hover, write, fill, submit, go) or near a
  planner verb (OSA edit distance 2). **Deviation:** distance 1 when either word has at most 3 letters, so
  sentence starts like "The ...", "So ...", "It ..." (distance 2 from tap/say/wait) stay quiet; misspellings
  of short verbs with a ref or quote are still caught by those rules. All the evaluator's inputs are in
  ACTION_SHAPED (red against the old rule, green now); `<invoke name="tap">`, `<parameter ...>e8</parameter>`,
  "> Note: ..." and "1) Open the menu ..." moved there too (quote, ref, near-verb, action word). The live
  prose, `<invoke>` and `</invoke>` stay quiet. Security LOW taken: at turn end, when any line was skipped,
  one fixed text-free line `{tag} skipped N non-action lines` (stdout), tested never to echo the text.

## 2026-12-21: F194 keys judged against a fresh focus (builder, branch f194)
- Contract Rev 1 folded in the evaluator's REVISE (2 HIGH, 2 MEDIUM, 5 LOW). Red tests, then the build: a
  stale-focus keys Return or cmd/ctrl shortcut is judged on the one focused row of a fresh observation taken
  right before it (armed Live: the step check's; Rehearsal: one read-only step observe, none more after one
  unanswered look). Typing keys, space and delete stay stale. Cards re-check against the judged fresh focus;
  the confirmed path never re-binds. ADR 0062. `session.py` unchanged.
- make lint 0; make test 14934 + 96 timing passed, Swift 402/403 (`liveBeginningDuringASavePostponesTheReload`
  passed alone: load flake). 27 builder mutants killed (docs/sprints/F194.md § 9).
- Flags for review: `merge_looks` sits in `resolver.py` because the F186 guardrail only lets plumbing read
  subrole/in_web (adding fresh_focus to its allowlist was refused; a human call). Production
  `omnibox_pins.PINS` is empty, so batch B1–B3 (Chrome navigation) can't pass until a real Chrome pin lands
  from the B1 probe. Next: evaluator pass with mutants, security review; not merged, `passes` unchanged.

## 2026-12-21: F188 Sends and Spends on, one tap, built (branch f188; pending evaluator + security review)
- **Contract** docs/sprints/F188.md (D1–D8, Rev 1 self-review, Rev 2 evaluator REVISE folded in). Red d581ccbe;
  the first builder died mid-wiring (network outage, full disk); a second session reviewed its uncommitted files
  and finished the build.
- **Built:** `hc.safety.spend` (money press → `always_confirm.spend` in every UI language and profile; spend's
  own failed read → `name_floor.unknown`; strong signals only on value and named near text), `hc.safety.pay_words`
  (20 locales), wider `label_words.money` / new `strong_money`, built-in labels all on with an import-time order
  guard, `hc run` labels line, app channel 1.6 `state.labels` (Python + Swift strict decoder, menu line).
- **Deviations** (sprint build notes): existing red-team / name-floor expectations gain `always_confirm.spend`
  beside their denies; RUF001/RUF002 per-file ignores for the two word-list modules; Spends-off denies wider
  (features.json notes).
- **Batch B (human):** B1 app menu shows the labels line; B2 `hc run` on a priced button shows a would-ask spend.
## 2026-12-21: F188 security fix round (branch f188; evaluator PASS, security review BLOCKED → fixed, pending re-check)
- **Human decision 2026-12-21:** sends ask once in every language; a send never just runs (ADR 0055 § 3, spec S-4).
- **H1** `hc.safety.send_words` + `hc.safety.send`: send/reply/respond/answer/post/publish/forward/share/comment
  words in English and every shipped locale, plus icon-only sends (paperplane, arrow.up.circle, arrowshape.turn.up.*),
  tap `always_confirm.send` on every press path in any UI language; label stage reads them (Sends off: `label.sends`).
  Shared press reading moved to `hc.safety.pressed`; matching to `hc.safety.locale_words`.
- **H2** `hc.safety.ui_locales` (34 locales, Apple link + date); pay words added for ca, hr, el, he, hi, hu, id, ms,
  ro, sk, th, vi, kk, sl; guardrail checks pay and send words against the one list.
- **M1** money moves (deposit, withdraw, transfer, sell, trade, bet, swap, top up, cash out, redeem, enroll...).
  **M2** script fold drops tatweel and intra-script spaces; mixed look-alike scripts → `name_floor.unknown`.
  **L3** app labels line and Session gate read `profile_labels.session_labels`. **L4** wording kept, residual pointer
  in ADR 0055 (README F169 must carry it). Evaluator LOWs 1, 2, 4 done.
- **Open:** "Sort order" (classifier `order` keyword, pre-F188) still taps spend; the coordinator listed it as
  just-runs. Narrowing the classifier is out of this fix; propose a backlog item if wanted.
- **Next:** security re-check with the mutant list in docs/sprints/F188.md; then merge.
## 2026-12-21: F188 security re-check fix round 2 (branch f188; pending security re-check)
- **HIGH** (re-check BLOCKED): submit and the main send/reply nouns are send words in every shipped locale
  (提交, 送出, 提出, 제출, Soumettre, Einreichen, Übermitteln, Prześlij, Подать, Υποβολή, הגש, जमा करें, Ответ,
  תשובה, Vastaus, "Antwort an alle"...); per-locale SUBMIT row in `test_send_taps.py` (Sends on → send tap,
  Sends off → `label.sends`). "Valider", "Zatwierdź" left out (ADR 0055 residual).
- **LOWs:** exact `arrow.up` / `square.and.arrow.up(.fill)` send icons; `script_fold` drops dashes, connectors,
  periods and middle dots inside other-script runs ("Отпр-авить", "送·信", "إ-رسال"); spend words invest, stake,
  staking, exchange, convert, mint, claim, bridge; ADR 0055 notes value-only / named-near send words aren't read.
- **Process:** mutants run only on scratch copies (no in-place edits, no bytecode in the tree); pytest's ini
  `pythonpath` puts `brain` first, so a mutant copy needs `-o pythonpath="<copy> tests"` (sprint notes list
  R-a..R-f). Earlier in-place "killed" claims are unverified.
- **Results:** safety + redteam + guardrails 6359 passed; `make lint-brain` green; full `make test` skipped
  (disk 2.1–5.2 GB free, under 6 GB).
- **Backlog proposal:** walker reports an `<input type=submit>` value as its label (so value-only sends read).
- **Next:** security re-check, then merge.

## 2026-12-21: F188 merged with main (F194) on branch f188 (builder; not merged to main)
- Conflicts resolved (features.json notes combined, progress kept both, test imports union). Ten F194 tests
  assumed the old Sends/Spends-off defaults; each pinned Sends off, so each now names LABELS_OFF / labels_off
  (keys_focus_support SENDS_ON sets spends=False). No tuple changed; none loosened (docs/sprints/F188.md,
  "Merge with main"). action_paths.py split: FUTURE moved to tests/guardrails/action_future.py.
- Results: 14759 passed, 1 skipped, 5 e2e errors (hc-client not built; disk under 5 GB); lint-brain green.

## 2026-12-21: F193 contract Rev 1 (builder; proposal for the planner)
- Contract Rev 1 folds the evaluator's REVISE (4 HIGH, 4 MEDIUM, 6 LOW) and the coordinator's R3 decision
  (bring-forward allowance one per app per task; ADR 0061 note). No second review round. Not built.
- **Proposal: reword features.json F193 steps 4, 10 and 11** (planner only; the contract already follows this):
  - Step 4: "... -> target and claims unchanged and a fixed line; the re-plannable outcomes (failed,
    unverifiable, refused expired/busy) give the planner a NOTE that the app didn't open; the terminal
    refusals and no_answer end the run with their fixed line (ADR 0060)".
  - Step 10: "No switch cap (L36): 20 retargets to distinct running apps in one scripted task, and 20
    alternating A/B retargets with a verified non-launch step between each, both reach done (each gated,
    claimed and released in order); bouncing between the same apps 3 or more times with no other verified
    step pauses and asks (human 2026-12-21; paused why 'switching'); a fake double-Esc stops it at once with
    every claim released, Live end and task replacement do the same, and F068's step cap counts each launch
    as a step once F068 lands".
  - Step 11: "... every claim the task took is released (registry holds nothing this task claimed), and the
    next task starts in the target the app bar chose (L17), not the last app switched to; clearing S-4b
    approvals at task end is F189's (asserted there)".
## 2026-12-21 — F191 app catalog (builder, branch f191; not merged)
- Merged main 90e3eb8c (F063, F067, prose fix). Red tests committed first (cfd7f1e1), then brain + Swift
  sources (protocol v1.12 apps/apps_result, AppCatalog, TaskApps, LaunchTrust ~/Applications + cryptex Safari
  link, AppsService on its own queue, hc-apps-check). Brain subset green; Swift test run, `make lint` and
  `make test` **paused: disk under 5 GB** (2.7–3.0 GB free). Build notes and mutant list: docs/sprints/F191.md § 14.
- Missing: disk headroom for parallel Swift builds (each worktree's `.build` is 0.8–1.2 GB). Proposal: a
  shared build cache or pruning merged worktrees' `.build` before new builds.
- 2026-12-21 F191 resumed after disk pause: Python suites (15,256 passed, 1 skipped), `make test-client` and
  `make lint` green. Catalog p95 2.78/3.17/3.73 ms after the ignorable compiled class (21.9–26.4 ms before);
  timing and post-pause fixes in docs/sprints/F191.md § 14. Awaiting evaluator + security review; not merged.
- 2026-12-22 F195 built (fast mode, branch f195): closing a tab or window (cmd+w, cmd+shift+w, cmd+alt+w, a
  window's AXCloseButton, Close menu items) is a new `close` intent class that just runs with
  `note:always_confirm.close`; quit (cmd+q, cmd+alt+escape, Quit items, other "close" wording) keeps
  `always_confirm.quit`; "Close account" is a delete. Save sheet answers judged as before. 12/12 mutants
  killed; unit/redteam/guardrails and lint-brain green. Proposal for the planner: plan.md § 4.2 should list
  the `close` class. Batch B (Live, Chrome: "close this tab" no card, "quit Chrome" card) pending. Not merged.

## 2026-12-22 — F192 launch any app (builder, branch f192; not merged, passes unset)
- Branch f192 from f191 d90e665e + main, then main again after F191 merged (1405ea18). Moves-only commit for
  size (Session._private_refusal → session_steps), red tests (f4f44896), then the build (63949550).
- The gate resolves a planner `launch` against the task's AppCatalog: exact tiers only (folded bundle id,
  name, last component, as a union), never-names and never ids with no card, high-risk apps one tap,
  look-alikes denied over Unicode UTS #39 confusables 18.0.0 (pinned: sha256 6ed3ee96…5b92, Unicode License
  v3, checked at start, exit 10 on a bad file), well-known names bound to their bundle ids, one refresh on an
  unknown name, Private mode resolves only its app, the act carries the exact resolved id. A launch ends the
  task with one fixed line (the ambiguity question comes from the catalog) and a dropped-lines count.
- Deviations and the M1–M41 table: docs/sprints/F192.md § 9. Two need a reviewer's eye: R10 could not move
  `submit`'s body (session_choke / F179 guardrails), and the F048 registry gained one pinned ctx store site
  (launch_catalog.prepare). No Swift or protocol change; F191 security LOW 2 (LaunchTrust `anchor apple
  generic`) is ADR 0061 residual 9 + backlog.
- Proposal for the planner: an app-channel field so the app bar shows the ambiguity question (backlog).
## 2026-12-21: fix-f053-activation brought up to main (pending evaluator; not merged)
- **Branch** fix-f053-activation: main merged in (182 commits). The only conflicts were F185's `fence` beside
  D5's `onReport`, and both were kept. `f053-protocol` was already on main.
- **Already on the branch:** C0 (honest outcome; "macOS didn't bring X forward; click X once, then run
  again"), the probe-only rungs `ax_frontmost` / `workspace_open` with their guardrails, and the D5
  diagnostics (`bring_forward` lines in client-events.jsonl, `hc-bring-check --queue`).
- **New this session:**
  - C0 now also covers F185's `replaced` answer (red/green, `TaskCancelBringTests`).
  - The hc-bring-check `--queue` closure is boxed so it builds without warnings under main's concurrency
    checks.
- **Evidence:** main's batch B sitting 3 ran F053 B1 5/5 (pty, TextEdit home), so the batch B failure didn't
  reproduce. B5's `unknown_front` points at unknown frontmost reads in hc-client, which D5 measures.
- **Left:**
  - the live re-check (addendum § 9: D5 tool/client runs, B1 ×5, B5);
  - then the human's C1/C2 decision (ADR 0024) only if macOS drops the request.
  - F053 stays `passes` as it is.
- **Checks:** `make lint` green.
  - `make test`: pytest 14528 passed + 94 timing, all green.
  - Swift had one flake: `ModelSetupModelTests.liveBeginningDuringASavePostponesTheReload`, a menu-bar test
    this branch doesn't touch, at load ~80. It passed 5/5 alone, and the full `swift test` rerun was green.
  - Flake proposed for the backlog.
## 2026-12-22: fix-f053-activation: the evaluator's three surviving mutants (pending re-evaluation; not merged)
- **Main merged** (f0d836c7: F063, F067, F188, F191, F194, the prose fix). Only the progress log conflicted;
  both sides kept.
- **Tests added** (addendum § 8, "Evaluator FAIL fix"):
  - S8 `aRunTheFenceEndsIsStillReportedOnce`;
  - S10 `aHoldCarriesItsReads`;
  - S19 the duplicate rung in `theDefaultProbeIsUnchanged`.
- **Bug found by S10:** the hold path copied `flight?.reads` after `handOff` had cleared the flight, so hold
  reports always carried zero reads. `handOff` now returns the reads with the record.
- **Mutant proof:** each new test fails against its mutant in a scratch copy of `app/` (deleted after).
- **Checks:** `make test-client` green (2308 Swift tests, corpus regenerated). `make lint` green.
  - `pytest -n 2 tests/unit tests/guardrails tests/e2e`: 14704 passed, 1 failed.
  - The failure is `test_catalog_timing.py::test_build_and_one_lookup_p95_under_5ms` (F191, `timing`, meant
    for the serial pass). It measured p95 7–9 ms at load average 10–33, alone too. This branch doesn't touch
    the catalog.
  - An earlier run had 146 transient e2e errors while free disk fell to about 1–3 GB (other worktrees).
    `tests/e2e` reran green (297 passed), and so did the full rerun above.

## 2026-12-22: F192 launch any app merged WITHOUT deep review (human: ship fast)
- Repo moved to ~/dev/handcuffs (fresh clone; iCloud "Optimize Mac Storage" had evicted .git objects and sources
  under ~/Documents, which broke worktree creation with "Stale NFS file handle"). Old branches fetched as old/*.
- Recovered uncommitted F192 security-LOW work (55e47b5f: more terminals/IDEs high-risk, lookalike tightening),
  merged main in, `./init.sh` green: 16518 passed + 101 timing, Swift green, lint green.
- **Merged without evaluator or security review** (human 2026-12-22: "ignore deep reviews for now and ship").
  `passes` stays false; the review debt is open. Next: F193 (building on f193-build), then F068, F195 merge.
- 2026-12-22 F195 merged WITHOUT deep review (human: ship fast): main merged in, `make lint` + `make test` green
  (16696 passed + 101 timing, Swift green). `passes` stays false; evaluator/security review and the Chrome batch B
  check are open.
## 2026-12-22: F193 the task follows the app, built on `f193-build`; merged without deep review (human 2026-12-22)
- **What:** after a launch the client verified (Live), or a Rehearsal launch of an app already running, the
  task moves into that app (`hc.session.retarget`). The new app is claimed before the old hold ends and the
  old claim is released, and a stop is checked between steps. The old table, refs and re-binds are dropped and
  `allowed_apps` becomes the new app only. The next turn observes the new app and gets the NOTE
  `now in <name> (<bundle id>)`. Launching the current app is `Same` (`already in …`). A launch that didn't
  open re-plans with `<bundle id> did not open (…); still in <current bundle id>`. A cold launch settles
  (≤ 10 re-observes, 200 ms apart). The bring-forward allowance is one per app per task. Every claim the task
  took is released on every end. No switch cap, but bouncing between the same apps 3 or more times with no
  other work pauses (`switching`). New `retarget` timing span. The planner prompt's first line and launch
  line changed.
- **Process (human 2026-12-22, ship fast):** no contract round, no mutants, no evaluator or security
  subagent. The tests were written next to the code, not committed red first. The lean gaps are listed in
  docs/sprints/F193.md § 9. `passes` is not flipped. Batch B (Live) is not run.
- **Commits:** 8542591c, the moves-only size refactor (turn_parts.py, session_claims.py, session_halt.py),
  then the feature commit.
- **Checks:** `make lint` green.
  - `make test`: 16,560 passed and 1 skipped on the parallel pass. The serial timing pass had 100 passed and
    1 failed: F191's `test_catalog_timing`, the known GC-tail flake. It passes alone, and F193 doesn't touch
    the catalog.
  - `make test-client` green.
- **Proposed for the planner (features.json F193, contract Rev 1 M8/H1):**
  - step 4: only the re-plannable rows (failed, unverifiable, refused expired/busy) give the planner a NOTE;
    the terminal rows (ADR 0060) end the run with their fixed line;
  - step 10: "20 retargets to distinct running apps, and 20 alternating moves with verified work between them,
    never pause; bouncing between the same apps 3 or more times with no other verified step pauses and asks";
  - step 11: S-4b approvals are asserted by F189, which isn't built.
- **Backlog notes:**
  - for F068: each launch counts as a step;
  - for F141: record launch steps;
  - for F190: the "did X" lines read the progress records, which name the new app;
  - for F063: undo after a move.

## 2026-12-22: live-default: the menu-bar app starts in Live (merged without deep review (human 2026-12-22))
- Human decision (explicit, overriding "Default to dry-run" for the app): "start in live, and do it quickly i want
  to ship". ADR 0063; CLAUDE.md's dry-run line now scopes dry-run to the CLI.
- `LiveSwitchModel.launch()` grants Live once per launch, before the first spawn; the host keeps that grant for
  the session (Stop, crash, retry, back-off and a saved setup respawn Live). Only "Switch to Rehearsal…", a
  `live_refused` tree (stop gesture / Input Monitoring / Accessibility) or Quit drops it. Refusal shows
  "In Rehearsal: Live needs …" in the menu. The first-time explanation and its stored flag are removed.
- Model setup may save in an idle Live session (never while a task runs).
- `hc` CLI unchanged (dry-run default). No `passes` flipped. Review debt open: no contract, evaluator or
  security review. Proposed for the planner: amend spec US-6/S-6 and F120's text to point at ADR 0063.
- 2026-12-22 live-default merged to main (b54eb7d7): pytest 16743 + timing green (catalog timing flake passed alone);
  Swift 2058 passed, `ModelSetupModelTests.aTaskBeginningDuringASavePostponesTheReload` failed once at load 14–25 and
  passed 5/5 alone (same load race as the old `liveBeginning…` name). Backlog: make that test load-independent; also
  the menu-bar app ignores SIGTERM (needs kill -9 to restart; seen twice today).
## 2026-12-22 — F068 the planner turn loop (branch f068; merged without deep review (human 2026-12-22))
- **What:** a task now keeps going turn after turn in Live: observe → plan → act/verify (lines stream, F066),
  then a fresh look and the next planner turn, until the planner writes `done` (exit 0), `fail` (`could not`,
  exit 11) or `ask`, or the step cap (30 per task, `RunSettings.max_steps`) ends it `partly done` (exit 11).
  `say` is shown (`<tag> says: "…"`), never executed; `look` / `find` end the turn. Every line still goes
  through `Session.submit` and the gate first. Each launch counts as a step (F193), and a planner turn with no
  input step counts as one. The cap replaced F067's interim 10-turn cap (and F193's `turns - moves` check).
  One end line per task (done / partly done / could not / paused, the model's text escaped and capped, and the
  changes per app from the outcome records; `done` only when no step is `couldn't check`, F092) plus a
  `task_end` record (ids, closed enums, integers). `ask` waits on `TurnIO.ask` when a channel exists, appends
  the answer to the task as the user's words (the model's question never goes back into a prompt) and re-plans
  from a fresh observation; with no channel the task pauses (exit 11). Stop / replacement win over every end;
  claims are released by run_turn's `finally` on every end.
- **Decisions (docs/sprints/F068.md):** the loop runs in Live only (Rehearsal posts nothing, so it keeps one
  pass); `RunSettings.loop` defaults True for production, and the pre-F068 single-pass fixtures pass
  `loop=False` (guardrail tests/guardrails/test_task_loop_static.py keeps brain code from turning it off).
- **Files:** new `hc/session/run_loop.py` (the turns, moved out of run_once.py), `task_loop.py`, `task_end.py`;
  run_once.py, turn_parts.py, replan.py, run_text.py (TURN_CAP gone), outcome_log.py (`category` public),
  cli/task_body.py. Tests: tests/unit/session/test_task_loop.py (16, incl. put-then-Return across turns),
  the guardrail above; F067's turn-cap test now asserts the step cap.
- **Checks:** `make lint` green; `make test` green: 16,761 passed, 1 skipped; timing pass 101 passed; swift
  suites green.
- **Process:** ship-fast (human 2026-12-22): no contract round, evaluator, security review or mutants.
  `passes` not flipped.
- **Left out / proposed for the planner:**
  - an answer channel for `ask` in `hc run` (terminal) and in the app tree (protocol message + Swift UI);
    until then `ask` pauses there;
  - the dispatcher's `held: live input needs gate tickets (F037)` line for say / ask / done / fail in armed
    Live (cosmetic);
  - F068 notes not done: red-team re-run on the real confirm wiring, `deny.focus_unknown` rename, per-app
    language, AppTreePrompter wiring.

## 2026-12-22: PRODUCT MODE (human direction; docs/launch.md § P supersedes earlier order)
- Feature freeze on everything but: F068 turn loop + 5 everyday tasks, the visible experience (design doc first),
  onboarding, installable app (F159/F160, SIGTERM fix), public snapshot, demo script. Merge on green lint+test;
  one security pass only for permission changes (today's F192, launch fix, F193, F195, live-default, F068 under
  review now). Parked on their branches: replay (`f140-wip`), multi-agent, benchmarks, F094, F109, F110.
- Live arm refused in the app at 12:07 (`arm` span `refused`): secure input is off, so the client lacks
  Accessibility or Input Monitoring. Cause to fix in F159: hc-client runs from app/.build/debug, ad-hoc signed
  (cdhash identity), outside the stably signed bundle; the move to ~/dev changed its path too.
- Review debt (merged without deep review today): F192, F195, launch-from-high-risk fix, F193, live-default, F068.

## 2026-12-22: F159 bundled brain runtime + F160 DMG (branch f159) — merged without deep review (human 2026-12-22)
- **Merged without deep review (human 2026-12-22)**: no contract round, evaluator, security review or mutants.
  `passes` stays false for F159 and F160; that review debt is open. F158 is NOT done: release signing is
  `HC_RELEASE_SIGNING_MODE` (default `adhoc`; the `handcuffs dev` identity is refused for releases, ADR 0057 (e)).
- **What landed** (ADR 0064, renumbered at merge): `make app-release` builds `app/.build/handcuffs.app` with python-build-standalone
  20261215 / CPython 3.14.11 (install_only_stripped, SHA-256 pinned and re-verified) + the locked runtime wheels
  (by hash) + `brain/hc`, precompiled, scanned (`tools/bundle_scan.py`), nested code signed inside out.
  The app runs `<bundle python> -I -B -m hc.entry session` (Info.plist `HCBrainRuntime`). `make dmg` builds
  `app/.build/dmg/handcuffs-0.1-not-notarized.dmg` (+ `.sha256`, + tester notes `.txt` with the Open Anyway steps).
- **Bugs found by running the bundle**: hc-client needs the `handcuffs_HCProtocol.bundle` resources (now in
  Contents/Resources); `hc.cli.host` treated the app carrying the interpreter as an "interpreter app", so every
  bundled session was refused as host-unknown (now only an app whose Contents/MacOS executable *is* the
  interpreter counts); SIGTERM never quit the app (terminate ran inside the signal source's main-queue block and
  deadlocked AppKit's `.terminateLater` wait; now handed to `RunLoop.main.perform`).
- **Client grants**: `make app-dev` and the release app both ship `Contents/MacOS/hc-client`, signed with the app's
  identity and identifier `dev.handcuffs.client`; the app names it to the brain (`HC_CLIENT_PATH`, computed from
  its own bundle). Dev DRs: app `identifier "dev.handcuffs.app" and certificate leaf = H"33fd…045d"`, client
  `identifier "dev.handcuffs.client" and certificate leaf = H"33fd…045d"`. Release (ad hoc) DRs are cdhashes.
- **Proof** (outside the repo): the DMG mounts read-only with exactly `handcuffs.app` + `Applications`;
  `hdiutil verify` and the `.sha256` pass; the copied app's python imports `hc` with `env -i`; launched via
  `open` the process tree is HCMenuBar → bundle python3.14 → bundle hc-client; spawn → `ready` p50 ≈ 330 ms;
  SIGTERM ends all three; `codesign --verify --deep --strict` still passes after running (nothing written).
  Size: app 71 MB, DMG 41 MB.
- **Checks**: `make lint` green; `make test`: 16720 passed + 101 timing (the F191 catalog p95 timing test failed
  once at load 40 and passed alone), 2315 Swift tests green.
- **Still manual / open**: a release identity (F158) so grants survive updates; clean-account install walk-through
  (F160 step 4); x86_64 runtime (arm64 only); Developer ID / notarization; the human approval of the runtime pin
  (L4) is recorded as given by the 2026-12-22 "proper standalone product" direction — confirm.

## 2026-12-22: Human decisions (product mode)
- **Design: Graphite** (docs/design.md direction A). Build the visible experience in Graphite.
- **Asks (autonomy policy):** sending and spending stay ON and ask once. Everything else that asked before just
  runs: delete, quit/close, high-risk apps (terminals, IDEs), unreadable/unnamed controls in normal windows.
  Kept as a security floor unless the human removes it: macOS permission grants (system prompts) and password
  managers. Always: double-Esc/Stop, never type into secure fields. Unreadable labels inside real dialogs are
  judged by the model's decision check, not by word lists (human: dictionaries don't scale).
- Vision (human): extreme autonomy by voice — multi-step, multi-app in one utterance, background apps, near-real-time
  listening, visible cursor, no permission prompts beyond the above.
## 2026-12-22 — Speech download from the menu (branch speech-download; merged without deep review (human 2026-12-22))

- **Why**: the human's Mac has en_IN supported but not installed (`hc-stt-check probe`: `assets_not_installed`), so
  ⌃⌥V only said "On-device speech isn't ready on this Mac." ADR 0065.
- **What**: the menu shows "Download speech for English (India) from Apple" when the model is supported but missing;
  the click is the consent (`AssetInventory.assetInstallationRequest` + `downloadAndInstall`, transcriber first,
  dictation fallback), then "Downloading speech… N%", then "Speech ready". Failure: "Couldn't download speech. Check
  your internet and try again." with the row kept for a retry. A speech refusal on ⌃⌥V now points at that row (or
  shows the progress). No size shown: the API doesn't expose one.
- **No restart**: the client advertises `on_device_stt` when a model is usable or downloadable, and caches only a
  usable probe, so the next press after the download listens.
- **Files**: HCAppCore/SpeechSetup.swift (model + text, fake-tested), HCMenuBar/SpeechAssets.swift (the app's only
  Speech import; guardrails G-V3 and the F093 scan allow exactly that path), MenuModel/MenuRenderer row,
  PTTModel `speechHint`, VoiceWiring `advertises`, ListenController probe cache.
- **Checks**: `make lint` and `make test` green. No evaluator, security review or mutants (ship-fast; review debt).
- **Needs a live check**: click the row on the human's Mac, watch progress, then hold ⌃⌥V. Not run by the builder.
## 2026-12-22: chrome-focus — "everything is not allowed in Chrome" (branch chrome-focus) — merged without deep review (human 2026-12-22)
- **Merged without deep review (human 2026-12-22)**: no contract round, evaluator or mutants; one security pass. Checks: `make lint` green; `make test` 16917 + 101 timing (catalog p95 flaked once under load, passed alone) + Swift green.
  ADR 0067 (renumbered at merge).
- **Finding (read-only, Chrome 159.0.8154.113, macOS 27.2.1):** Chrome reports no focused element only while
  it isn't the active app (`AXFocusedUIElement` -25212 on the app; its tree is on: 400-row walk, both address
  bars). `AXManualAccessibility` is unsupported in Chrome (-25205); a balanced `AXEnhancedUserInterface`
  true/false returned -25208 and focus stayed absent. So the client change the brief proposed (set
  `AXEnhancedUserInterface`) was NOT made: it doesn't help, and ADR 0017 bans it. With Chrome in front, focus
  is reported (F194's Live record).
- **Gate:** hard-deny lets no-text shortcuts (cmd+l/t/n/w/r/f/g/1-9/left/right, cmd+shift+t/n/w/r/g,
  ctrl+tab, ctrl+shift+tab) past `secure-unknown` when the resolver reports no focus; typing, paste, Return,
  cmd+a/c/x/z/d/q and other ctrl/alt chords stay denied; a secure focus or resolver error still denies.
- **Pin:** first production omnibox pin, Chrome 159 (`AXTextField`, no subrole, "Address and search bar"),
  fixture `tests/fixtures/omnibox/chrome-159.0.8154.113-macos27.2.1.json` (from the walk row; Chrome was in the
  background, so not a focused probe; D4 saw no other native field). A Return after a query in Chrome's address
  bar now runs with no card. Safari: no pin (not running).
- **Also:** the secret scan's public-hash list gains F159's python-build-standalone SHA-256 (main was red).
- **Proposed feature (planner):** bring an on-screen but not frontmost target forward through the gate before
  a turn that plans `keys` (F053 only brings `off_stage` apps forward), so typing/Return in Chrome can be judged
  on a real focus. Until then, a voice task in a Chrome window behind another app still gets "Not allowed" for
  typing and Return.
- **Security pass (one, 2026-12-22): CLEAR, no HIGH.** Open for the human:
  - MEDIUM: the pinned address bar makes Return on a planner-chosen `https://host/?d=…` card-free, which is
    a channel to any host (spec S-2a accepts address-bar Return as navigation). Suggested: card-free only for
    plain search queries, and a card for a value that parses as a URL or host.
  - MEDIUM: the resolver's `focused()` gives `(None, ok)` for stale, no view, several focused rows and a
    focused-but-unshown row as well as for a real "no focus", so the exemption covers all of them. Today
    that's harmless (every chord in the set is non-text). Suggested: a separate "observed, zero focused
    rows" signal before the set grows.
  - LOWs: cmd+w can close a background Chrome tab with no card (F195, accepted); Chrome's default suggestion
    can differ from the typed value; the allow-listed hash is public.
## 2026-12-22: music-fixes (branch music-fixes) — merged without deep review (human 2026-12-22)
Three problems the human hit live in the menu-bar app (Live): "open Music" left Music behind; "click Start
Listening" asked a grant card; clicking Yes on the card never registered. No evaluator, no mutants; one
security-reviewer pass (result below).
- **1. "Open X" brings X to the front.** Root cause: by design (ADR 0033 M24) `LaunchTrust.open` used
  `OpenConfiguration.activates = false`, and a launch of a running app did nothing; the brain's follow-up
  bring-forward then refused (`refused_no_home` in the human's log). Now `activates = true`, and a launch of a
  running app opens it again (activating) behind the same `gate()` as a cold launch. The agent's "ask before
  bringing apps forward" toggle asks for a launch too (`FocusChangeStage`). Guardrail `onlyTheLaunchActActivates`
  replaces `launchNeverActivates`. ADR 0033 update.
- **2. Grant by structure, not vocabulary (human decision; no word list added).** Music's main window probes
  read-only as `AXWindow`/`AXStandardWindow` + SwiftUI hosting views, so the walk already said `none` there;
  the card came from a modal context (most likely Music's welcome sheet) plus `grant:unreadable` ("listening"
  not in the English UI list). Now: (a) client walker: a root is a dialog only for `AXDialog`/`AXSystemDialog`;
  unknown, floating, missing or unreadable subroles are a normal window; (b) brain: context None/unknown is a
  normal window, every control of a system prompt process (`grant.SYSTEM_PROMPT_APPS`) is modal; (c) in a real
  dialog grant/context words and `grant:unnamed` still ask; an unreadable label alone goes to a new decisions
  check (grant.v1, `hc.safety.grant_model.GrantModelStage`, right after always-confirm): only the model's `no`
  clicks; yes/unsure/timeout/malformed/error/offline/out of scope ask. New span `decision_grant` (plan.md 4.4).
  ADR 0025 update.
- **3. Yes didn't register.** Root cause: `ConfirmButton`'s title `NSTextField` subview covered most of the
  button and took the hit test, so mouseDown/mouseUp never reached the button (the brain's `confirm` span:
  `timeout` at 30 s). Fixed with `hitTest` returning the button (test red before). Also accept mouse subtype 3
  (trackpad touch) in `ConfirmAssist` and `LiveClick` (origin rule unchanged; unmeasured on hardware: measure
  with `hc-card-check`). ADR 0053 update.
- Also: shortened a comment in tests/unit/safety/test_tickets.py that made `ruff` (E501) fail on main.
- **Still manual:** a live check of all three in the real app (the human's running app was not restarted).
- **Not done, needs the human:** making bring-forward work live (an Accessibility `AXFrontmost` write plus a
  main-window raise as a production rung ahead of `activate(options:)`; live evidence: "open chrome, new tab,
  open youtube" stopped when `bring_forward` failed after 2.2 s). ADR 0024 says adopting the probe-only rungs
  needs a human decision, and widening BringForwardScan to allow it was refused without one. The change is small
  (one HCReach file, a new `ActivationRung.axFrontmost` first in RealActivator's ladder, the scan allowance).
  Security review LOWs from this branch: grant.v1 doesn't name delete/erase (MEDIUM, but the human's new policy
  drops delete asks); Chrome-style permission bubbles may report a non-dialog subrole (probe once); spec S-4/S-4a/
  B-23 drift (planner); trackpad subtype unmeasured; grant.v1 sends near text for named controls; launch focus
  has no recent-typing check.
- 2026-12-22 ax-frontmost (human approved in their own session): bring-forward's first rung is Accessibility
  `AXFrontmost` + raise main window (HCReach/RealAXRaise.swift, ADR 0024 amendment). Merged without deep review
  (human 2026-12-22); one security pass.

## 2026-12-22: Autonomy policy (branch autonomy; merged without deep review (human 2026-12-22))
- **What (ADR 0067, spec S-3a/S-4/S-4a):** only sending and spending ask (once), plus the security floor. Now
  just run with `note:<rule id>`: delete (`always_confirm.delete`, `name_floor.delete`, `keys:unplaced`), quit
  (`always_confirm.quit`), high-risk apps for every verb incl. launch and bring_forward (`risk.high_risk_app`:
  terminals, IDEs, editors, Installer, Script Editor, Automator, Shortcuts; the live Cursor "bring forward" card
  is gone), select-all-erase, and a tap into a long note in a normal window (`name_floor.oversized`).
- **Still asks:** send (incl. Return/line break in a terminal), spend, grant, password managers (new rule
  `risk.password_manager`, own list + loader floor, launch and inside), `risk.error`, and the reading floors
  (failed read, bidi, oversized names, mixed-script look-alikes, anything unreadable with a dialog up).
  **Still denied:** secure fields/credentials, never-allowed apps, look-alikes, claims, scope, unresolved targets.
- **One switch back:** `rules/confirm.toml` `[asks]` (five bools, all false as shipped; no other key accepted;
  absent table = all ask). Mechanics tests run with `pytest.mark.asks_on`; the policy is pinned in
  `tests/unit/safety/test_autonomy_policy.py` and the updated red-team rows. `risk.py` split (`risk_rules.py`).
- **Not done (overlaps other branches):** "unreadable/unnamed controls in normal windows": unresolved targets are
  hard-deny's `secure-unknown` (chrome-focus branch); unnamed controls only ask in dialogs via `grant:unnamed`
  (grant.py, music-fixes branch).
- **Security pass (one reviewer round):** HIGH ctrl+m/ctrl+j/ctrl+o ran a typed terminal command with no ask
  (they were unplaced deletes) → now a send tap everywhere (`keys:send:control`); MEDIUM typed control
  characters → send tap (`put:control`; the planner parser already refuses them); LOW long_text_tap in web
  content/combo boxes → native text areas/fields only. Open LOW (backlog proposal for the planner): run the
  hostile/red-team modules under both `[asks]` settings, not only `asks_on`. Live Cursor case (bring_forward
  card) pinned by a test.
- **Checks:** `make lint` green; `make test` green in this worktree. `passes` unchanged; review debt: no evaluator.
## 2026-12-22: Graphite UI, the visible experience (branch graphite-ui) — merged without deep review (human 2026-12-22)
- **Merged without deep review (human 2026-12-22)**: UI only; no contract round, evaluator, security review or
  mutants (review debt). Not merged by the builder. Checks: `make lint` green; pytest 16917 passed; Swift 735
  tests, all app/overlay targets green. Under load average 43–83 (other builders), two tests in code this
  branch doesn't touch failed: `test_catalog_timing` p95 (19.7 ms vs 5 ms, the flake chrome-focus also saw) and
  `HoldSlotTests.abortVsReleaseOneActivation` (30 s wait; passes alone). Re-run both on a quiet machine.
- **What the user sees** (docs/design.md direction A; boards in `docs/design/built/*.png`, light + dark):
  - **Atlas**: the built-in agent (`agt_cli`, profile `cli`) is shown as "Atlas" in the menu header, the task
    bar placeholder ("What should Atlas do?"), the step panel and the confirmation card. One value,
    `AgentName` (HCAppCore), overridable with `defaults write <app bundle id> HCAgentDisplayName <name>` (read
    only; AppSettings' write allowlist is unchanged). Ids, profiles, the brain and the protocol are unchanged
    (`hc run` in a terminal still says `cli`).
  - **Tile in the menu bar**: 18 pt template glyph, 7 states (idle, listening, thinking, acting, needs you,
    done, stopped) from the snapshot, push-to-talk, the step feed and the card (`TileState.of`). Needs-you's
    orange badge is the only colour. Live is now the glyph alone (every launch is Live, ADR 0063); Rehearsal
    shows the fixed word "Rehearsal" beside it (was: "LIVE" beside a hand glyph). Accessibility labels name the
    mode and state.
  - **Step panel**: an opaque, non-activating, never-key panel 8 pt under the menu bar, top-right; it moves to
    the top-left when the target app's front window (window-server bounds only) would be under it. Task, steps
    ("Opening Google Chrome…", "Typing into “Search”…") with check / spinner, esc esc keycaps and Stop (the
    menu's Stop route). Ends with "Done: <task>" (Undo only when undoable), "Stopped. Nothing else will
    happen.", Rehearsal's fixed plan line, or an error in one human sentence + "Try again" (reopens the task bar
    with the task filled in; nothing is sent until the user submits). The task bar keeps the typed input.
  - **Caption**: while ⌃⌥V is held, a 44 pt card on top of the column with the sanitised transcript tail.
  - **Card**: Graphite restyle of ConfirmRenderer only ("Atlas wants your OK", trusted lines in SF Mono on a
    raised box, untrusted box below, countdown bottom-left, Cancel / Allow bottom-right). ConfirmButton,
    ClickGate, ConfirmPanel and ConfirmWiring untouched (music-fixes is fixing the click bug there).
  - **Cursor**: the F069 cursor is the Tile (signal orange for the default agent colour), glides 120 ms +
    0.25 ms/pt (cap 320 ms) and marks the point with a ring on arrival; Reduce Motion jumps. Stop still hides
    first; the panel stays click-through.
- **Not done / proposed (planner)**:
  - Undo never shows: the app channel's `result` has no undo signal (F063/F190 live in the brain/CLI). Needs a
    `result.undo` field (or an `undo_offer` message) plus an app → brain `undo` message.
  - The target ring is a circle on the cursor point: `overlay` carries a point, not the element's frame. A
    frame-shaped ring needs an optional `frame` in the overlay body.
  - Holding ⌃⌥V still opens the big task bar as before (PTTModel opens it); with the caption in place it could
    stay closed while listening. Not changed (PTT behaviour).
  - The glide doesn't arc; onboarding (§ P item 3) isn't part of this branch.
## 2026-12-22: chrome-task — "Open Chrome and search YouTube for lo-fi music" (branch chrome-task) — merged without deep review (human 2026-12-22)
Live evidence (Chrome in front, "open youtube in a new tab"): "1. Asking you before: ask you something", then
"Could not do it: the model didn't answer properly". No evaluator, no mutants, no gate change (no security pass).
- **Root cause of "didn't answer properly": not the model.** The human's timing log for that turn: inference
  `ok`, 435 output tokens (under the 1024 cap), one line parsed: the planner wrote `ask`. The app tree has no
  answer channel, so the task paused with exit 11 (`EXIT_TURN`), and `hc.app.result.classify` mapped every exit
  11 without a failed act to `planner_failed`. The "Asking you before" step was the Live dispatcher's `held` for a
  verb that is never input (ask/say/look/find/wait), which the progress feed read as a pending confirmation.
  Fixed: exit 11 after an `ask` is `cancelled` / `needs_answer`; a `held` with outcome `allow` for a non-input verb
  shows as a normal step; `ask` shows no step; the result carries the question (app channel 1.7
  `result.question`, escaped + capped to 200 by the brain, sanitised by the app; ADR 0036 update) and the bar says
  "<agent> asks: “…” — type your answer as a new task." The `planner_failed` sentence is plainer.
- **Latent cut-off (docs checked 2026-12-22, adaptive thinking + effort pages):** current Claude models think
  adaptively when `thinking` is omitted (the planner is `claude-sonnet-5-5`, default effort high) and thinking
  counts toward `max_tokens`, so 1024 could end a turn as `max_tokens` with no action text. Planner
  `MAX_OUTPUT_TOKENS` 1024 → 8192 (the adapter cap). New optional `effort` in an anthropic routing table
  (`output_config.effort`; not sent unless set, older models reject it). The inference span now carries `stop`:
  `cut_off` after a truncated chunk, or the closed name (`tool_use`, `pause_turn`, `refusal`, Gemini's finish
  names) from the adapter's fixed error text; tool_use/pause_turn stay errors.
- **Element table keeps the essentials:** prompt budget tiers put the app's own labelled controls (not in web)
  above labelled page content, so tabs, New Tab, back/forward stay when a long page is trimmed (address bar is
  editable: already tier 2; focused: tier 1). Client walker (HCAccess): web areas are walked after every window's
  native rows (same paths/fingerprints, only order changes), and the focused element keeps one reserved row under
  the 400 cap. Cap, budget, visit and depth limits unchanged.
- **Planner prompt:** act on sensible defaults; `ask` only for real ambiguity or the user's own choice; look after
  a line that changes the window; browsers: cmd+t, address bar put + Return, page search box + its search button,
  tap a result to play. Golden updated. Note the gate still asks for Return in an in-page search field (R2-2), so
  the prompt says to tap the page's search button; the pinned Chrome address bar Return runs with no card.
- **Tests:** a recorded-shape Chrome table (tests/unit/session/chrome_support.py) and scripted planners through the
  real Session/Gate/Dispatcher/tickets/ActSender (test_chrome_tasks.py): "open youtube in a new tab" (cmd+t, look,
  put address bar, Return, look, done) and "search YouTube for lo-fi music and play the first result" (put search
  box, tap Search, look, tap first result, done) both reach `done` with no denial; the ask case ends
  `cancelled/needs_answer` with its question; essentials survive trimming of a web-first table.
- **Coordinator follow-up (live "open chrome" from Cursor: 3 failed launches, then "every step was not
  allowed"):** failed steps are not denials. New result reasons `launch_failed` (+ `app_name`, the catalog name)
  and `steps_failed` (app channel 1.7); the bar says "I couldn't open Google Chrome." / "I tried, but the steps
  didn't go through in the app."; `all_denied` only when the gate denied. A launch whose app already failed to open
  in this task is never sent again (checked before the gate with the gate's own resolution, so it can only stop
  things): the task ends "could not: couldn't open Google Chrome." and the re-plan note after the first failure
  says not to launch it again (F193's 3-tries rule for launches is replaced; its test updated).
- **Still needs a live check:** that Sonnet 5.5 now writes these lines (not `ask`) for both tasks; the new
  question line in the bar; that the reordered Chrome walk keeps the address bar/tabs/focus under the cap; the
  bring-forward fix (pending a human decision) is still needed when Chrome isn't frontmost. Suggest
  `effort = "low"` in the human's `[planner]` table for speed (ttft was 4.4 s) after a live A/B.

## 2026-12-22 — speech-fix: "Speech ready" but PTT "didn't catch that" (branch speech-fix; merged without deep review (human 2026-12-22))

- **Diagnosis (unified log, read-only; ADR 0065 amendment)**: the model *is* usable by hc-client: the speech daemon
  subscribes and finds the asset for `dev.handcuffs.app`, which is hc-client's responsible app (TCC shows the same).
  `hc-stt-check probe` from a terminal reads the terminal's own subscription, so `supported` there is expected. Every
  press ended 35–190 ms after the audio engine started, right after the ⌃/⌥ key-ups (300–400 ms after the press):
  a quick press records almost nothing, hence "Didn't catch that".
- **Fix**: a press released within 1.5 s that heard nothing now says "Keep holding the push-to-talk key while you
  speak, then let go." (PTTModel, injectable clock, tests). `hc-stt-check probe` prints that status is per app.
  No app → brain → client install path: not needed (evidence above).
- **Open (needs the human)**: hold ⌃⌥V *and keep all three keys down* for the whole sentence. If it still stops
  early while holding, Carbon may report a release when ⌃/⌥ are let go with V still down; then consider a
  tap-to-start / tap-to-send mode (PTTModel; needs a product call and coordination with the Graphite UI work).
- **Checks**: `make lint` + `make test` green. No evaluator, security review or mutants (ship-fast; review debt).

## 2026-12-22 — tap-to-talk: the voice key is tap to start and ends by itself (branch tap-to-talk; merged without deep review (human 2026-12-22))

- **Why**: live, every hold of ⌃⌥V ended 35–190 ms after the mic opened (⌃/⌥ key-ups 300–400 ms into the press).
  Human decision: "yes switch to tap to start". ADR 0068.
- **What the human does / sees**: press ⌃⌥V once (no holding) and speak. The Tile shows listening and the Graphite
  caption shows the words live; the big task bar stays closed. Stop talking: ~0.8 s later it ends by itself and the
  task starts (same submit path as typing; F185 replacement; the gate decides everything). Press ⌃⌥V again to end
  sooner; Esc cancels (nothing sent). Say nothing for 5 s: it stops and the caption says "Didn't hear anything."
  for 3 s. 30 s cap unchanged. A refusal at the press (busy, mic off, no target, speech not ready) opens the bar
  with its line as before. Menu: "Press ⌃⌥V and speak"; submenu renamed "Voice key". Typed tasks unchanged.
- **Built**:
  - App (HCAppCore): `PTTModel` is press-to-toggle (start / end; a press within 0.4 s of the start is auto-repeat),
    no release API, `HotkeyDispatch` routes no releases; no-speech window 5 s (cancel + hint), 2.5 s without new
    words → `listen{end}` (backstop); `TaskBarModel.prepareVoice` captures the target without showing the bar;
    `VoiceHint` + `Caption(mic:heard:hint:now:)` show the end line. The speech-fix "keep holding" hint is gone.
  - Client: f094 merged (energy VAD endpoint, early finalize, stt_tail). `ListenConfig.tapToStart` (800 ms endpoint,
    finalize at 300 ms) in `VoiceLive`; `.endpointed` goes on the wire as `finishing`. **F094 MEDIUM fixed**:
    `commitLock` removed; the commit status is reported with no lock held and a final arriving meanwhile is held on
    the utterance and sent by the finish right after (CommitReportTests: re-entrant and blocking `onStatus`).
  - Esc: the client's listen-only stop tap forwards each user Esc (not auto-repeat, not ours) to
    `VoiceWiring.escape()` (own queue → cancel). Nothing is consumed; double-Esc Stop unchanged; the menu-bar app
    still has no event monitors (G-T4).
- **Tests (fakes)**: PTTTapTests (start on press with the bar closed, releases not routed, auto-repeat, client end
  of speech submits once, words-then-quiet end, second press ends / third ignored, Esc cancels silently, 5 s
  no-speech hint + caption expiry, cap, refusal opens the bar, menu copy), VoiceEscapeTests, CommitReportTests;
  existing PTT tests moved to second-press semantics.
- **Checks**: `make lint` + `make test` green (one earlier `make test` run had Python timing tests fail at load
  average ~130 from other builders; the timing pass alone and a later full run were green). No evaluator or mutants
  (ship-fast). One security-reviewer pass (voice input path): **CLEAR**, one LOW fixed: an Esc landing while a final
  waited for its commit report was lost (the utterance had gone idle) and the final was submitted; now the
  utterance stays current until the commit is reported and a cancel drops the held final
  (`aCancelWhileTheFinalWaitsDropsIt`). Informational LOW (already in F102 notes): with auto-commit, speaker audio
  heard after a press is submitted unless the user presses Esc; the caption shows it and the gate decides.
- **Needs a live check**: endpoint levels on the human's mic (800 ms feel; a noisy room may need the 2.5 s
  backstop); Esc needs the stop tap's Input Monitoring grant.
- **Proposed (planner)**: F094 LOW backlog still open (mic stop before idle in deliverFinal, EndpointConfig µs floors,
  hasText non-whitespace, audioQueue init SPI) plus its hardware check; F094 `passes` stays false (no evaluator).
## 2026-12-22: launch-live — "open youtube in chrome" from Cursor (branch launch-live) — merged without deep review (human 2026-12-22)
Live evidence (15:28 and 15:38, Cursor/"Grok Build" in front, Chrome running at /Applications/Google Chrome.app
pid 736): "✓ Opening Grok Build", launch dispatch `failed` after ~1.9 s twice, the task never moved to Chrome;
ended "I couldn't see Grok Build's window" (15:28) and "Something went wrong inside handcuffs" (15:38). No
evaluator, no mutants; one security-reviewer pass (launch running-check).
- **Root cause 1 (client, the launch failure):** `LaunchTrust.isRunning` looked for a kernel executable path
  inside `<bundle>/Contents/MacOS/`. Chrome runs its main executable from a code-sign clone
  (`/private/var/folders/…/X/com.google.Chrome.code_sign_clone/…/Google Chrome.app.bundle/Contents/MacOS/Google
  Chrome`; probed read-only on the human's Mac: 0 hits for pid 736), so the launch never saw Chrome running,
  opened it (Chrome came forward), polled 1.5 s and answered `failed/timeout`. Fix: `RunningCheck` (pure, tested)
  also counts a process whose executable is the bundle's own `CFBundleExecutable` in some `Contents/MacOS/` and
  whose running code meets `identifier "<id>" and anchor apple generic and certificate leaf[subject.OU] =
  "<trusted bundle's Team ID>"` (dynamic check by pid). Probe: Chrome seen in ~28 ms, a wrong id refused.
  ADR 0033 update. What is opened is unchanged (trusted URL, same gate).
- **Root cause 2 (brain, the "Something went wrong"):** after the failed launch Chrome was in front, so the task
  brought Cursor forward; the bring-forward's own dispatcher record (verb `bring_forward`) reached the Live
  progress feed, which counted it `internal`, so the result was `failed/internal` whatever happened next (any
  Live app-tree task that needed a bring-forward ended that way). The Live feed now ignores that record's
  `acting`/`held`; a denied bring-forward still counts denied (security pass MEDIUM: a re-bring denied after a
  Yes must never read `done`).
- **Security pass:** no HIGH; MEDIUM fixed as above. Backlog LOWs: `isRunning` re-reads the bundle's
  executable name + Team ID on every 25 ms poll (measured ~28 ms per call incl. the dynamic check; cache per
  launch); a second same-signer copy of an app (e.g. ~/Downloads) counts as running (open still targets the
  trusted URL); harmless pid-reuse race between proc_pidpath and the dynamic code lookup.
- **Labels:** a launch step's `progress.app` is the gate-resolved `launch_bundle_id` (was the task's app), so the
  panel says "Opening Google Chrome"; the panel never names the task's own app on a launch line ("Opening the
  app…" instead) and the ending names the app the task last acted in (Chrome after the move), not the app it
  started in.
- **Tests:** RunningCheckTests/CloneRequirementTests (clone counted only when signed, helpers never asked),
  StepFeedAppTests, progress feed tests, and tests/e2e/test_app_tree_launch.py through the real app tree: task in
  Cursor → `launch "Google Chrome"` verified → `keys cmd+t` sent to Chrome → `done`; a failed launch (with and
  without Chrome coming forward + bring-forward of Cursor) ends gave_up / launch_failed / partial, never internal.
- **Human should see now:** "Opening Google Chrome" ✓, then the steps in Chrome, then "Done: open youtube in
  chrome". Needs a fresh app build from this branch; a live check that Chrome's launch now verifies at once.
## 2026-12-22 — chrome-typing: `put` into Chrome's address bar / a new Notes note (merged without deep review (human 2026-12-22))

- **Live evidence:** Chrome frontmost, "open youtube in a new tab": "✓ Pressing keys", "✓ Looking", "✓ Typing into
  Google Chrome" x3, "Partly finished: 3 not allowed." Same shape in Notes ("Write a new note that says…").
- **Not the gate.** The human's timing log (read-only) shows each `put`'s `dispatch` span `failed` right after an
  `ok` pre-act reach: every put was allowed, ticketed and sent; the client failed it. Offline, the real gate
  ALLOWs both tasks on a real Chrome walk (read-only capture, three windows, anonymised:
  tests/fixtures/chrome/chrome-159-new-tab-walk.json) and on a Notes shape with the body appearing after
  `tap New Note` + `look` (tests/e2e/test_chrome_typing.py).
- **Cause 1 (Chrome):** the client never built `set` (the planner's `put … replace`, which chrome-task's prompt
  asks for in the address bar): `ActExecutor` answered `failed/unsupported`. New `TextSet` (HCClient): judged focus
  required (`set` is now a typing op in ActChecks), effect gate before each write, select (0, len) then one
  `kAXSelectedText` write, byte-exact read-back; single-line roles, or any text role when the field is empty;
  token fields (U+FFFC) refused; a read-back of the text plus a suffix that is exactly the selection (Chrome's
  inline completion) is verified. Read-only check of the human's Chrome 159: the omnibox's value, selected text
  and range are all settable.
- **Cause 2 (Notes):** a new note's empty body answers `AXValue` with kAXErrorNoValue (AXNumberOfCharacters 0,
  read-only check), which the client read as unreadable, so insert and set failed `unsupported`.
  `RealAXEditBackend.stringValue` reads exactly that pair as "".
- **Honest panel (app channel 1.8, ADR 0036 update):** a failed act was counted `denied` with no line, so the
  panel kept the check and said "not allowed". Now the feed re-sends the `acting` step as kind `failed` (panel:
  a cross, "Couldn't type into …"; bar: "N. Didn't go through: …") and the result is `partial` + `steps_failed`
  ("Partly finished: N steps didn't go through.") when every missing step failed in the app.
- Security pass (one): no HIGH. MEDIUM noted, not fixed: a `set` over existing text settles the undo journal
  `uncertain` (no proven range, undo models inserts only), so it can't be undone. LOWs: inline-completion
  verified in any app (not only the omnibox); token-field refusal added.
- **Still needs a live check:** `put … replace` into Chrome's omnibox (and whether Chrome's inline completion
  changes what Return opens), and insert into a new Notes note. Latent, not fixed: `put` needs the target to be
  the focused element (F060 focus-first is not built), so a page search box that isn't focused is refused
  `focus_changed`.
## 2026-12-22 — speed: voice to action faster (branch speed; merged without deep review (human 2026-12-22))

- **Why:** human: "from voice to action the execution of task is super slow". The 2026-12-22 timing log (read-only):
  ttft p50 1.4–1.9 s per planner call (Sonnet 5.5, adaptive thinking at default effort high), one call per step
  ("look after a line that changes the window"), the first request waiting ~190 ms on a second warm HEAD at task
  start, and 800 ms tap-to-start endpoint. ADR 0069 (docs links inside).
- **Planner thinking off + effort low by default** (`hc.providers.anthropic_thinking`): `[planner]` Anthropic
  routes without `thinking`/`effort` get thinking off (Sonnet 5.5: `between_tools`; `disabled` is a 400 there)
  and `effort = "low"` where the model takes effort. Opt back in: `thinking = "on"` (+ `effort = "high"` = old).
  Bad pairs (off + xhigh/max) fail at start-up. `[decisions]` unchanged.
- **Prompt caching:** system prompt sent as one `cache_control: ephemeral` text block (no beta header); screen,
  task and notes stay after it. `cache_system = false` turns it off. Golden request bodies updated.
- **Fewer calls:** prompt asks for every sure line in one reply, `look` only when the window will change before
  the next line, `done` in the same reply. Gate unchanged: a line after a structural change is still refused
  `deny.plan_stale` and re-plans (new chrome tests: one-reply put+return+done is one call; cmd+t in the same
  reply still re-plans). Golden prompt regenerated.
- **Overlap:** the voice relay re-warms the route at `finishing` (speech pause); the pool skips a warm whose ok
  warm finished < 1.5 s ago (`WARM_FRESH_S`), so the first turn no longer waits on a redundant HEAD.
- **Endpoint 600 ms** (was 800; `EndpointConfig.tapToStartEndpoint`); test: a 500 ms breath never commits.
- **Estimate (not measured live):** first action after speech ~3.0 s → ~1.3–1.6 s; 5-step task ~10–12 s → ~3–5 s.
- **Not built:** speculative planning on the early transcript (needs the turn's own observation + session tag
  reused when the final matches; design in ADR 0069), pre-observe during speech, endpoint as a user setting.
  Fast route option: `claude-haiku-4-5` (leave `effort` unset) — faster/cheaper, weaker on long tables; human's call.
- **Needs a live check:** `cache_read_input_tokens` > 0 from turn 2 on; ttft with thinking off; that Sonnet 5.5
  writes several lines + done in one reply; no premature cut at 600 ms.
- Tests: `make lint` green; `make test-client` green; brain 17247 passed — `test_catalog_timing` failed once
  under load (1-min load ~18) and passes alone 3/3.

## 2026-12-22 — keystroke-typing: typing works in fields that ignore AX writes, and puts focus their field first (merged without deep review (human 2026-12-22))

- **Why:** human 2026-12-22 "i want typing to work everywhere". Built on main ce28e425 (chrome-typing's `set`).
- **F184 widened (client):** new `HCClient/TextType.swift`. `TextInsert` and `TextSet` call it only after their one
  `kAXSelectedText` write reads back unchanged (reported written or failed), or when that attribute isn't settable,
  with the caret already at the insertion point (re-read). It types exactly the gated text as key events (keycode 0
  carrying a Unicode string, ≤ 20 UTF-16 units per event, whole grapheme clusters, 1 ms between events) through
  `HeldLedger` to the target pid. Multi-line roles (AXTextArea: Gmail body, Slack, Notion, Docs, contenteditable,
  Electron editors) get `\n` as Shift+Return, never a bare Return (guardrail-pinned); a send stays the planner's
  own `keys return`. Before every down: latch, Live, task fence, Secure Event Input, the judged focus (the target),
  frontmost unchanged vs the step. A 100 ms settle wait catches a late AX write (never typed twice); a first-chunk
  probe stops an app that translates the keycode instead of the string; the read-back polls ≤ 1 s (byte-exact →
  verified with range; NFC/NBSP/line-break folded → verified without one; else `unverifiable`). Refused: controls,
  tab, CR, U+2028/9, bidi and every other format character (but ZWJ), > 4000 units, `\n` into single-line fields.
  Apple docs (checked 2026-12-22): `CGEvent.keyboardSetUnicodeString` (macOS 10.4+; states no length limit, its
  Discussion says apps may ignore the string → mandatory read-back); `kAXFocusedAttribute` (settable to true).
- **HCInput:** `InputEvent.text`; `HeldLedger.down/up(text:)` (keys only, ≤ `maxUnicodeUnits` = 20, else
  `.invalid`); `RealEventSink` sets the string. Releases after a stop carry no text.
- **F060 focus-first (client):** a put whose target isn't focused (YouTube's search box) used to be refused
  `focus_changed`. `ActChecks` now passes insert/set with `focusFirst` when the target is an editable, non-secure
  text row and the focus is the walked, non-secure element the gate judged (or none, when it judged none);
  `HCClient/FocusFirst.swift` runs the effect gate, one `kAXFocused = true` write, polls ≤ 300 ms, and
  `ActChecks.refocused` makes the typing `Passed` only when the focus is exactly the target. No click fallback.
- **Guardrails, updated exactly:** `ledger.down(`/`ledger.up(` in ActExecutor + TextType only; `edit.setFocused(`
  in FocusFirst only; the edit backend makes exactly three AX sets (kAXFocused to true only); the real sink's
  Unicode call pinned; new TextTypeGuardrailTests (Return only under Shift, no buttons/AX writes, callers =
  TextInsert/TextSet). Old "never keys" expectations in TextInsert/TextSet/ActExecutor tests now expect the fallback.
- **Merge fix (main):** a denied bring-forward is a denial, not an app failure (no `steps_failed`); the launch e2e
  `keys cmd+t` ending is `partial/steps_failed` (chrome-typing's rule). ruff E501 in progress.py rewrapped.
- **Security pass (one):** HIGH fixed: typing a put into a terminal/IDE would drive the program in it with no ask
  (high-risk apps just run since ADR 0067) → no keystroke fallback in risk.toml's `[high_risk_app]` bundles (client
  list, drift test against risk.toml). MEDIUM fixed: focus-first never takes a focus the gate didn't judge. LOWs
  fixed: unwalked focus never moved; late AX write settle; Cf characters refused. LOW open: keycode 0 carrier
  while the user physically holds Cmd (row 9b waits for keys up before the act, not per key).
- **Not changed:** the brain gate (a line break outside the editors/devtools allowlist still asks once as a send;
  Gmail/Slack multi-line puts ask once), the planner prompt, the wire (a partial typing is `unverifiable`; the
  typed count is a client log line only).
- **Still needs the batched Live check (F184/F060 stay `passes: false`):** YouTube search box in Chrome, a Gmail
  body, Slack (Electron), FixtureApp web view field with AX writes ignored; no stuck keys after.
- 2026-12-22 keystroke-typing merged to main: brain 17248 + 101 timing green; Swift 2213 passed, `BundledBrainTests.theRuntimeKeyWinsOverTheDevScript` failed once in the full run (`.parentUnsafe`, temp-dir permissions under parallel suites) and passed 3/3 alone. Backlog: make that test's temp dir private to the test.
## 2026-12-22 — live-retry: a passing Live refusal resumes by itself (branch live-retry; merged without deep review (human 2026-12-22))

- **Why:** live case 18:21: the launch's Live was refused (`stop_gesture`; Input Monitoring granted, most likely
  Secure Event Input on in another app). A minute later it was off, but the app stayed in Rehearsal ("Live needs
  Input Monitoring") and "open Google Chrome" ran as "Would open". ADR 0063 amended (end of the ADR).
- **Pause** (`HCAppCore/LivePause.swift`): a `stop_gesture`/`unavailable` refusal (never `not_trusted`, never
  after the user chose Rehearsal: `Snapshot.rehearsalChosen`) is `secureTyping` while Secure Event Input is on
  (the app reads it at each publish, `HCMenuBar/SecureTyping.swift`) or `resumable` once the Rehearsal tree is
  ready with no `live_block` (the brain's tap mirror re-reports on change).
- **Resume:** `LiveSwitchModel.autoResume` on a resumable snapshot (same LiveGrant path as the launch; performed
  on the next main-queue turn; at most 3 asks until Live is confirmed on, i.e. the brain armed; security review
  HIGH, fixed: the spawn-time Live indicator reset the count and let `unavailable` refusals loop);
  `resumeForTask` on each task sent while still resumable. The brain still decides (TapWatch + client arm check): no Live without Accessibility and a healthy tap.
- **Tasks while paused** are refused with a plain line and not kept (secure typing: "Live is paused because
  another app has secure typing on…"; resumable: "Turning it back on now: send that again"). Spoken tasks show
  the line in the caption. Menu: "Live paused: another app has secure typing on (a password field). Live resumes
  when it's off." vs the Input Monitoring line.
- Guardrails widened (read-only file): G-T4 Carbon files and F035 "secure input read in one file" allow
  `HCMenuBar/SecureTyping.swift`. No protocol change (the heartbeat still says only ok/unhealthy/absent).
- **Security review LOWs (backlog):** no "stay in Rehearsal" while paused; a Stop while paused is followed by the
  automatic resume once the cause is gone.
- **Not built:** holding a task across the Live respawn (it would need a queued action surviving a Stop); a
  client-reported tap cause on the wire (would need a lockstep protocol minor).
## 2026-12-22 — reach-any: reach an app's window on its own (merged without deep review (human 2026-12-22))

- **Live case:** "open Google Chrome and … open Granola" → "Opening Granola" → "I couldn't see Granola's window. Bring
  it on screen and try again." Read-only probe (`hc-reach-check com.granola.app`): Granola running, Stage Manager on,
  window a strip thumbnail (`off_stage`). After the launch Granola was already frontmost, so the F053 engine refused
  (`targetIsFrontmost` → unreachable, exit 4); off_space / minimized / fullscreen / hidden were never brought forward.
- **Now (ADR 0070):** every running-but-not-showing code (off_stage, off_space, minimized, fullscreen) gets the one
  gated, disclosed bring-forward per app per task. The client picks window steps from its own fresh check: unhide
  (hidden), `AXMinimized = false` on one window (minimized), reopen (no window at all: NSWorkspace open of the
  trusted copy that is this very process; never a Stage Manager strip app), then the AX ladder activates (switches
  Space / stage) and it waits up to 2 s. An app already in front is fixed in place (no activation, no hold). A stop
  or abort between steps sends nothing more and activates nothing (security pass MEDIUM, fixed). Then a fresh look and
  the task goes on. If no window comes: "Granola didn't open a window." (exit 17, app channel 1.9 `no_window`); the
  generic line is now "I couldn't bring up X's window." Two `launch` lines in one turn both run; the task follows the
  last. Electron: unchanged, F065's AXManualAccessibility probe runs once the window is up.
- **Pins:** one file per new API, once each (RealUnhide, RealAXUnminimize, RealReopen; composite RealWindowRepair built
  only by BringForwardWiring): BringForwardScan, GuardrailTests, FlagScan (one AX write: AXMinimized false),
  ActGuardrail (`activates=true` allow-list + RealReopen).
- **Not changed:** a step-level `unreachable` (the app moved between steps) still ends the run (the user moved it);
  the planner prompt still says launch ends the turn (speed builder's file): proposal for the planner: "to open
  several apps, write one launch line per app".
- **Backlog (security pass LOWs):** reopen uses `activates = true` (a second, async activation path outside the
  ladder; could land after an abort's restore; fix: activates false + narrow ActGuardrail carve-out); reopen's
  check-then-open race could cold-start the same trusted copy if the app quits in between; the in-place run isn't
  counted in `inProgress` (the focus lease still refuses acts); pin RealReopen to exactly one `.open` call and
  `createsNewApplicationInstance=false`. Also: off_space can't tell "another Space" from "no window" on the wire, so
  that timeout always says "didn't open a window".
- **Needs a live check:** a fresh app build from this branch; "open Granola" with Granola in the Stage Manager strip,
  minimized, hidden (cmd+h) and with its window closed.
## 2026-12-22 — front-ok: an app already in front (or no app to go back to) is never refused (merged without deep review (human 2026-12-22))

- **Live (main 07efadff):** "Can you open YouTube in a new tab in Chrome?" from Cursor: launch Chrome verified →
  retarget → `bring_forward` `refused_no_home` → "I couldn't bring up Google Chrome's window." The engine still
  needed a distinct, restorable home; right after an activating launch the frontmost read failed or named a
  non-user app (the panel / menu-bar app), so it refused.
- **Fix (ADR 0070 amendment, client engine only):** target front → in place (ok when reachable; already reachable
  with its window on stage: nothing done); frontmost unknown after one retry → in place, nothing activated; a
  non-user or own app in front → the target is activated from it, no hold. A regular user app in front is still
  home and restored. In-place "user moved on" only counts after the target was seen in front. Tests:
  BringForwardFrontTests (front after launch, front with window, unknown front, accessory/own app front, stop
  before the in-place activation, F053 unchanged without the backend).
- **Checked:** brain asks only for not-ok reach codes; `bring_back` with no client hold is `none` (no line); the
  card re-bring and the brain hold handle an in-place `ok`; F193 bounces count moves, not bring-forwards.
- **Security pass:** no HIGH. MEDIUMs fixed: never activate from a non-user front while Secure Event Input is on
  (a password panel); an unknown front runs no activating window step (unhide, reopen). Backlog LOWs: the in-place
  activation isn't a tracked flight (`inProgress` false, a stop in the tiny window before `activate` still
  activates once); with an unknown front a user switch before the target is seen in front isn't detected (require
  `isFrontmost(target)` before `ok` there); our own app in front now loses focus to the target.
- **Needs a live check:** "open YouTube in a new tab in Chrome" from Cursor, voice.
## 2026-12-22 — voice-continuous: the voice key keeps listening until you press it again (merged without deep review (human 2026-12-22))

- **Human (20:21):** "the voice input cuts off after a few seconds, it should keep listening to me until i turn it
  off". Before: 600 ms endpoint (client), 2.5 s no-new-words end and 5 s no-speech cancel (app), 30 s cap.
- **Now (ADR 0068 amendment):** ⌃⌥V starts; pauses never end it (client `ListenConfig.voiceKey`: no endpoint, early
  finalize at 300 ms kept so the stop press is fast); ⌃⌥V again sends the whole transcript as one task; Esc cancels
  (unchanged, never swallowed). Cap 2 min (backstop 122 s, finalize timeout 3 s), caption countdown over the last
  10 s, then what was heard is sent. Caption: newest 140 chars of the sanitised transcript (head trimmed, up to 4
  lines) + "Listening — press ⌃⌥V to send, Esc to cancel". A final over the 2000-scalar task limit opens the bar
  with the text and "too long" (nothing sent). Menu: "Press ⌃⌥V to talk, again to send". Apple docs checked: the
  one-minute limit is SFSpeechRecognizer's (network); SpeechAnalyzer/SpeechTranscriber/DictationTranscriber state
  none.
- **Tests:** HCAudioTests/ContinuousListenTests (config, pauses never end, cap at 120 s), PTTTapTests (pauses and
  silence never end it, send with nothing heard, countdown start kept/cleared, too-long final opens the bar),
  GraphiteModelTests (prompt, countdown, long tail kept, controls stripped), watchdog pins to the live config.
- **Not touched:** planner / walker / gate (web-act builder's files). No evaluator, mutants or security pass (what
  can be submitted or authorised is unchanged: same submit path, same gate).
- **Needs a live check:** fresh app build; dictate ~30 s with pauses, press ⌃⌥V to send; Esc mid-dictation; let it
  run to the 2-minute countdown; look at the multi-line caption.
## 2026-12-22 — interact: one general interaction model for every app (branch interact; merged without deep review (human 2026-12-22))

- **Why (human rule 2026-12-22: fix the broader issue, not the screenshot):** live Granola "search for a transcript
  called opus" ended "⊘ Not allowed: look … The model didn't answer properly. Nothing was done." after three steps
  went through; live Chrome/YouTube looped on keys/wait/look with prose lines; Chrome's `keys` were refused twice
  while the human spoke from another app.
- **Reads are never "not allowed":** `READ_ONLY_VERBS` (look, find, wait, say, done, fail, ask; hc.core.action).
  The armed-Live step check never runs for them (a `look` after a `wait` was refused `deny.focus_moved`: a look is
  the fresh look). The progress feed never shows or counts a refused read; the app's StepText/TaskLines say
  "Couldn't look" if one ever arrives. Step refusals where the app moved on (focus_moved, stale_target,
  plan_stale, recheck_failed, unreachable, no_focus) show as `failed` ("Couldn't …"), never "Not allowed".
- **Type into what has focus:** `put focus "<text>" [where]` (parser; prompt ACTIONS). hc.session.focus_put takes
  one read-only step observe, picks the one focused row (same app and pid, newer gen, unique fingerprint, an
  editable text role, never secure by flag/role/subrole), adopts it in the resolver under `e900000+` (known only
  for that put; kept in `shown_rows` so a following Return is judged on it, F194) and re-submits the put through
  `Session.submit` (same gate, step check, ticket, client set/insert/keystroke paths). Else `deny.no_focus`,
  nothing typed, the run re-plans. Guardrail registry: focus_put.bind is a planner-path caller.
- **Keys go to the app in front:** hc.session.input_front: before any `keys` action in armed Live (own agent and
  app, no hold, not after the user moved away, ≤6 per task) the run's gated `rebring` brings the app forward (the
  client fixes an already-front app in place), held to the turn's end, home restored. AX-only acts (tap, put)
  stay in the background. Client check that refused (from code, live log has no reason): row 16 focus judge /
  keystrokes posted to a background app; not changed client-side.
- **Prompt (general patterns, no app names):** search (box on SCREEN, else tap Search or cmd+f / cmd+k, then
  `put focus`, then the search button or Return, look, tap the matching result), submit, escape, cmd+w, back
  (cmd+left in a browser), scroll then look, menus, wait 1000 before a look for loads. Cap 4500 chars. Golden
  updated.
- **Endings tell the truth (app channel 1.10):** `reply_cut_off` (stream ended part way) and `reply_unreadable`
  (only unparsed/prose lines) from `ProgressFeed.note` (the run's own out/err lines, counted only); any other
  discarded turn is `gave_up`, never `planner_failed`. The app's StepFeed keeps the last step that went through
  and the one that didn't: "Clicked “Search” in Granola, but couldn't type into it." / "…; nothing after that
  ran." — never "Nothing was done." after a step went through.
- **Gate rules unchanged:** a Return in an AX search field (role or subrole, native or web) just runs (F186); a box
  only *labelled* Search (YouTube's combobox, many Electron inputs) is still a send (one tap): screen text never
  qualifies a field. The prompt prefers the search button next to the box.
- **Not done / backlog:** "/" and cmd+[ aren't key names in the grammar (gate key tables); keystroke-typing
  fallback inside a put doesn't bring the app forward (the brain can't know a put will fall back); the
  web-act builder owns automatic re-observe after a focus move (a `wait` then input step still ends the run
  on `focus_moved`).
- **Security pass (one, no HIGH):** fixed LOWs: the adopted ref ends with its own put however it ended; a step
  refusal shows `failed` only when every rule id is a step refusal. **Open, backlog:** MEDIUM: input_front can
  pull the target app forward while the user is typing in another app (no hold, no `user_moved` yet), so their
  keystrokes could land in it; fix: treat a frontmost change away from the target after a bring/not-needed as
  `user_moved` for the task, or check recent user input before bringing. LOWs: the bring runs before the keys
  action is judged (a denied keys line still moves focus, ≤6/task); a `put focus` can't be confirmed (held →
  unknown_ref on the Yes, fails closed); a gate-denied say/ask is hidden; `note()` substring matches could be
  steered by echoed text (ending wording only).
- **Tests:** make lint green; brain 18k+ parallel green except `test_offline_guard::test_allowed_unix_path_rules`
  (only under a basetemp outside $TMPDIR, passes alone), timing pass green; Swift all suites green.
- **Needs a live check:** Granola search for a transcript, YouTube search from another app, a chat message, a
  rename dialog.
## 2026-12-22 — web-act: the agent sees the active content, re-plans after UI changes, stops looping, logs why (branch web-act; merged without deep review (human 2026-12-22))

- **Live cases:** Chrome "open chrome and open a new tab open youtube and search for lo fi music" ran 37+ steps
  of "press keys / wait / look" to the 30-step cap (a read-only walk of the human's Chrome afterwards showed 12
  fresh "New tab" tabs: every turn re-ran "open a new tab", because the next turn's note was integers only).
  Granola "search for a transcript": "Clicking 'Search'" ✓, "Waiting" ✓, "⊘ Not allowed: look", task ended.
- **Perception (general, any app):** the walker now walks each window whole (native rows, then its web areas)
  in the app's window order, frontmost first, so a background window's toolbar/tabs/page can't fill the
  400-row cap or the 250 ms budget before the front page (real 3-window Chrome walk: window 2's page was eating
  the cap). The prompt budget (prompts/budget.py) ranks rows of the first window (rows before the table's second
  AXWindow row) first: focused; state-bearing; labelled app controls; web controls and headings you act on;
  web text; text-less rows; then other windows; offscreen last. Fixture: a sanitized real Chrome walk shape
  (tests/fixtures/walks; no page text, generic chrome labels).
- **Closed loop:** a `look`/`find` after a wait is never re-checked (it is a fresh look; it used to be refused
  as "Not allowed" when the app changed while waiting). A moved focus or a failed re-check (client still there)
  re-plans from a fresh look instead of ending the task; the stale re-plan cap (2) now counts since the last
  verified step. Refusals the run re-plans from (`deny.plan_stale`, `stale_target`, `focus_moved`,
  `recheck_failed`) carry `"replan": true` in their record, which the app's step list ignores (no "Not allowed").
- **Live 23:10 / 23:29 (later the same evening):** "cmd+t ✓, wait ✓, ⊘ Not allowed: look" was the after-wait
  re-check refusing `look` on the focus the new tab took (fixed above); a stale-plan refusal of an input line
  (`deny.plan_stale`) now never pauses (re-plans, bounded by the no-progress check and the step cap). "Opening
  Google Chrome ✓, ✗ Couldn't press keys": the client refused the keys (the launch moved the front app after the
  step's observation). Client refusals `focus_changed`, `wrong_app` and `unreachable` now re-plan from a fresh
  turn observation like `stale`, once per stretch without verified progress; a second in a row ends with "the
  app moved again right before the step; stopped so I don't get in your way." (a user takeover is never fought).
  The refusal reason is in the steps log. Rig tests (real Session/Gate/Dispatcher/tickets, fake client):
  tests/unit/session/test_replan_wait.py.
- **Several windows (live, Chrome run 2: put/tap into "Address and search bar" failed; three windows had one
  each):** the prompt now shows another window only as its AXWindow row (and a focused row); its controls never
  reach the planner ("N of M shown" counts them). A `tap` on a text field / area / combo box / search field
  takes keyboard focus (FocusFirst's one `kAXFocused` write, after ActPress's target checks, enabled, Secure
  Event Input and the effect gate; verified only when the focus is then the target) instead of failing
  `unsupported`. A `put focus` is never refused `plan_stale` and re-bases the turn's stale baseline to the
  fresh look it was planned on (after cmd+t the new tab's address bar is the expected change). Prompt
  (interact is done; edited here): "After keys cmd+t, cmd+l, cmd+f, cmd+k or tapping Search, type with put
  focus"; browser rule uses cmd+t then put focus; "SCREEN shows only the front window; act there". Golden
  regenerated. Rig tests: test_focus_key_flow.py; Swift FocusTapTests.
- **Security pass (one, 2026-12-23):** HIGH fixed: a user takeover reaches the brain only as `focus_changed`,
  so the transient re-plan could fight the user. Now a client `focus_changed`/`wrong_app`/`unreachable`
  re-plans only when the input step before it was the agent's own launch or shortcut `keys` (they move the
  front app / focus), never after a recorded takeover (`left_alone/user_moved`), at most 2 per task (never
  re-armed by progress); a moved focus or failed re-check after a confirm card ends as on main ("the app
  changed while waiting for you; nothing was done."); after the planner's own `wait` it re-plans within the
  same 2. LOW fixed: the focus tap checks the latch first. Open (backlog): a client `user_input` refusal
  reason on the wire (lockstep protocol minor) to tell a takeover from the agent's own move; `focusHolds` in
  the focus tap; key `_adopted()` on the resolver's adoption record, not the ref number; MEDIUM: a page that
  moves focus after each Yes could show a second card for the same act (now ends instead after a card).
- **Live 00:56 (Return after a type "Not allowed"):** after `put focus`, the Return's fresh-focus re-bind
  (F194) matched two shown rows with one fingerprint (the real address bar and interact's adopted copy of it),
  so the focus stayed unknown and hard-deny refused the Return (`deny.secure_field`). The pick now prefers the
  real shown row; the Return in the pinned omnibox just runs. Rig test: Chrome cmd+t → put focus → Return.
- **Loops:** each next-turn note now also lists the steps already run, oldest first, in a closed vocabulary
  (verb, a keys combo of known key names, the target's role alias, "on the page", done / sent / may not have
  worked / not done; never labels, values, refs or typed text). 3 turns in a row with no new verified step
  (a repeated step pattern counts as none; wait + look count) end the task "could not: I kept trying the same
  steps without getting anywhere, so I stopped". A reply with no runnable line gets one fixed retry note; a
  second ends the task.
- **Diagnostics:** `~/Library/Logs/handcuffs/steps-YYYYMMDD.jsonl` (beside timing, 0600, 14 days, 20 MB/day):
  per step agent, run id, turn, step no., verb, bundle id, gate outcome + rule ids, dispatch event, act status +
  reason; re-plans (cause); the task end (done / partly / could_not / no_progress / no_actions / capped / exit +
  code). Every field closed or pattern-checked; tests feed free text into each field and run a hostile live loop
  (nothing written). `hc.telemetry.steps_log`; WRITE_SITES/agent-site registries updated.
- **Handed off (scope update):** the planner prompt (web examples, prose), read-only verbs never denied by the
  gate, in-page search-field Return asking (F186 R2-2: `web-search-field` still asks; YouTube's box is a combo
  box, so `keys return` there is a send and asks once — the prompt's "tap its search button" avoids it), end-line
  accuracy (`app/result.py`, `app/progress.py`).
- **Needs a live check:** fresh app build; the Chrome YouTube task and the Granola search task; then read the
  steps log for the run.

## 2026-12-23 — hands-free: one press, then just talk; each command sends on a pause (branch hands-free; merged without deep review (human 2026-12-23))

- **Why:** human 2026-12-23: "why do i have to press the push to talk button again to send, i just want it to be
  able to do it just by voice". ADR 0068 amendment (2026-12-23).
- **Built:** ⌃⌥V once turns listening mode on (`PTTModel.handsFree`); the client ends each utterance on a smart
  pause (`EndpointConfig.handsFree`: 1.2 s, or 2.2 s while the words end in a continuation word or a trailing
  comma — `UnfinishedSpeech`; `PauseDetector.unfinishedEndpointAfter`); the app classifies each final
  (`HandsFreeCommand`): 2+ real words → a task through `submitVoice` (F185 replace semantics kept; no queue),
  "stop"/"cancel" alone → the menu's Stop while a task is pending (else "Nothing to stop."), "stop listening" →
  off, filler/single words → ignored; then a fresh `listen{start}` (new id, new recognizer session). Off: second
  press (what was heard is still sent), "stop listening", Stop/tree end, refusal/failure, bar close, watchdog, or 3
  quick empty ends in a row. Esc cancels only the utterance. The target is re-captured when each command ends.
  Caption shows fixed hints while listening; new menu/caption copy. `VoiceWiring` drops finished begin tasks.
- **Tests:** HCAudio HandsFreeEndpointTests (pause, continuation extension, fresh session per utterance), HCAppCore
  PTTTapTests rewritten for hands-free (many commands per press, stop/stop listening/second press, Esc, noise,
  bidi, loop guard, cap, card refusal, target), HandsFreeCommandTests, HCClient HandsFreeWiringTests (12
  back-to-back utterances leave no begins behind). make lint, make test-brain (timing pass rerun alone: a catalog
  p95 flaked at load ~26), Swift targets in chunks: green.
- **Security review (one pass):** no HIGH. Fixed one LOW (a dropped `end` effect). Open for the human:
  MEDIUM speaker/room/media audio with 2+ words becomes a task (replacing the running one) with no key press —
  options: ignore finals while other audio plays, wake word on by default (seam: `HandsFreeCommand.classify`), or
  require the agent's name to replace a pending task; MEDIUM no idle limit on the mode (ambient conversation goes
  to the planner provider) — e.g. auto-off after 3 min with no task. LOWs (backlog): "stop" while `working` but no
  bar pending says "Nothing to stop."; "stop it"/"please stop" become tasks; `next()` reopens the mic during a
  card/stopping (submits are refused); a second press while finishing still sends the final; voice can now emit
  `.resumeLive` (same as autoResume, through LiveSwitchModel).
- **Needs a live check:** fresh app build; thresholds on the human's mic and voice; the gap between utterances.
## 2026-12-23 — pointer-click: a click ladder for every tap, ending in a real-pointer click (branch pointer-click; merged without deep review (human 2026-12-23))
- **Why:** steps log 02:35, Chrome "open YouTube … search for lo-fi music": `tap` "YouTube" failed `unsupported`
  ×4; 03:12, Music.app "play a random music": `tap` "Music" (a sidebar row's text) failed `unsupported` ×3.
- **Client ladder (ADR 0071, HCClient.ClickLadder):** after F057's target checks (text/images/groups/rows/cells
  may lack AXEnabled; never disabled), in order, moving on only when a rung did nothing: (1) AXPress on the
  target; (2) AXPress on the nearest pressable ancestor (≤ 3, unlabelled or labelled like the target, enabled,
  not secure, not a window control); (3) select the nearest `AXRow` (else the `AXCell`): one
  `kAXSelected = true` write (new `HCAccess/RealAXSelectBackend.swift`, pinned), verified when it reads selected;
  (4) AXShowMenu / AXPick for pop-up/menu buttons and menu items that offer no AXPress (closed `AXActName` switch,
  still one perform call); (5) the real pointer (`PointerClick`): HID-tap left down/up through `HeldLedger` at the
  visible centre (frame clipped to window and screen), only with the app frontmost, the window on top there the
  app's own (our overlay cursor looked through), the AX hit-test the target or an inert descendant; user hands
  quiet (no key/button, no mouse move for 300 ms, else `busy`), Secure Event Input, re-aim, effect gate; pointer
  restored unless the user moved it; re-observe → verified / unverifiable. Any rung that may have acted ends the
  tap (`no_effect` is re-planned and re-gated; never a second action on one decision). No double-click / "open".
- **Protocol v1.13 (lockstep):** `act_result.via` (press / ancestor_press / select / show_menu / pick / focus /
  pointer, or null; never on refused); fixtures + 3 invalid; the brain's steps log writes `via`.
- **Brain (hc.session.tap_fallback):** in armed Live a tap the AX ladder may not serve (text, images, groups, …)
  brings its app forward first through input_front's gated rebring (same cap, same "never"s); a target that
  still fails `unsupported` with the app in front is unclickable for the task: an identical tap is never
  dispatched again, and the planner gets one fixed note ("That element can't be clicked here … try another way:
  a keyboard shortcut, a different element, or searching instead").
- **Gate:** unchanged and not bypassed: every rung is the same `tap` decision (send/spend/grant/password managers
  still ask; the classifier is label-based, role-agnostic).
- **Guardrails:** CG mouse/pointer APIs only in `RealEventSink.swift` (one `post(tap: .cghidEventTap)` in the
  button branch; keys still `postToPid`; one pointer read, one warp; `.cghidEventTap`/warp banned elsewhere); the
  AX hit-test only in `RealAXHitTest.swift` (app element, read-only); the selection write only in
  `RealAXSelectBackend.swift` and only right after SelectRow's gate; the button down only right after
  PointerClick's gate; `RealPointer`/`RealAXHitTest`/`RealAXSelectBackend` built only in ActWiring.
- **Security pass (one):** HIGH fixed (no rung after an action that may have landed; hit-test through inert
  descendants only, never an ancestor; list/table/bar containers never clicked); MEDIUM fixed (re-aim before the
  gate). Backlog (proposed, for the planner): MEDIUM grant `unreadable-label` rule to cover every clickable role
  (brain/hc/safety/grant.py UNREADABLE_ROLES); LOW give HID-posted clicks a private CGEventSource marker and pin
  that our confirm card refuses them; LOW post a stop's/replay's spare button-up at the current pointer, not the
  recorded point; an "open" form (double-click / AXPress on a row) when the planner asks to open.
- **Notes:** F083/F130 notes updated (this is neither vision coordinates nor the opt-in pointer loan). The F069
  overlay already glides to the target row's centre, awaited, before every act.
- **Needs a live check:** fresh app build; Chrome YouTube task; Music "play a random music"; Finder sidebar; read
  the steps log's `via` per tap. Watch for: the overlay window vs the window-stack rule, `.hidSystemState` mouse
  times after our own clicks (only delays), hover-gated web menus (click reads `unverifiable`).

## 2026-12-23 — return-smart: Return that runs a search just runs in every app; real sends ask once (branch return-smart; merged without deep review (human 2026-12-23))

- **Why:** human 2026-12-23 ("after searching youtube in the search bar in chrome the agent should click enter or
  execute that search"). Return was a send everywhere but `AXSearchField`s and pinned address bars, so YouTube's
  combo box, Google/Bing boxes and Electron search inputs asked and the planner avoided Return. Fix the class:
  structure first, then the decisions model; no per-language word lists (ADR 0072).
- **Structure (just runs, `hc.safety.search_return`):** a field under an ARIA search landmark, a web combo box
  whose AX autocompletes, a native toolbar field (plus `AXSearchField` and pinned omniboxes as before), behind
  every F186 floor. Multi-line editors (Gmail body, chat composers) stay sends with no model call.
- **Model (`hc.safety.return_model`, template `return.v1`):** single-line fields with no structure, and text
  areas that autocomplete (Chrome new-tab box, Bing): `search` just runs, anything else asks once; send words
  in label/near/window title ask with no call; money keeps the card; out of scope / Private mode never sent.
- **Protocol v1.14** (renumbered at merge; pointer-click took 13): element facts `in_search`, `in_toolbar` (inherited, no new read), `autocomplete` (≤ 3
  budgeted reads per text row). Read-only Chrome probe recorded in ADR 0072 (YouTube itself not probed live:
  no YouTube tab in front and we don't navigate the human's browser).
- **Planner:** "Then keys return (or tap the search button); look, and tap the first matching result."; the
  YouTube put → Return → look → tap first result → done loop is pinned offline (test_chrome_tasks).
- **Security pass (one):** HIGH fixed: structural kinds keep the money / send-word / window-title floors and
  the Spends-off label deny (a checkout's autocompleting address box submits on Return). Backlog (MEDIUM):
  reset `in_search`/`in_toolbar` at each `AXWebArea` (iframe wrapped in `role=search`) and send landmark text
  areas to the model; require a fresh focus read whose facts agree before a structural kind just runs (state-
  dependent combobox roles). ADR 0072 § Security pass.
- **Checks:** make lint, make test-brain, Swift filtered suites (HCAccess, HCProtocol, corpus, HCBridge,
  fingerprint) green. Merged main (pointer-click, hands-free): renumbered to ADR 0072 and protocol minor 14.
- **Needs a live check:** the YouTube search-by-Return task in Chrome; a live read of YouTube's box facts with
  the walker (expect `AXComboBox`, `autocomplete: true`).

## 2026-12-23: VISION-FIRST PLAN (human; docs/launch.md § V, ADR 0073, docs/policy.md outline)
- New architecture: hybrid, vision-first computer use (Claude API computer use toolset per the current docs), AX as
  helper + click-point hit-test, old AX-heavy paths behind a flag. One policy table. Live VM scenario suite with a
  capability ladder gates merges (≥ 9/10 per scenario per level; 3× smoke after merges, 10× sign-off).
- Budget ≤ $25 per sign-off run, ≤ $100/week. Decisions: "Atlas, …" only while a task runs; listening auto-off
  after 3 min; ~0.5 s typing pause before switching apps; delete ~/Documents/handcuffs after the check.
- Why (the 22 live bugs of 2026-12-22/23, all above): AX-first assumptions, offline-only fakes, refuse-first gate,
  narrow fixes, dev-environment failures.

## 2026-12-23 — vf-design: vision-first design note + VM setup doc (branch vf-design; docs only, not merged)
- **docs/design/vision-first.md:** how the pixel path fits (brain `hc.cu` tool-use loop over the computer use
  toolset; client real input), AX context + click-point hit-test feeding the gate and step labels, the policy-table
  gate with a stale-click guard, extra tools (paste with clipboard save/restore, launch, spotlight, open_url,
  space_left/right), screen ownership (event-source marker, yield, 0.5 s typing pause), capture hygiene
  (`SCContentFilter` excluding handcuffs, password managers, hard-deny apps; Private mode = include-only; frames on
  change), coordinate mapping (fixed shot size per task, points-based map, refuse out-of-range, test table), speed,
  `CuProvider` interface, UI (`overlay.label` "Atlas · Clicking"), the `acting = "ax"` flag and its deletion bar,
  module map, protocol v1.15 sketch (`screen`, `hit_test`, `input` + results), 8 open questions.
- **Docs read 2026-12-23** (platform.claude.com computer-use-tool, vision-coordinates, vision, prompt-caching,
  browser-use-sdk, models overview): `computer_toolset_20260801`, no beta header; `claude-sonnet-5-6` is listed
  (also `claude-opus-5-6`, `claude-haiku-5-5`, …); 17 members; images must fit 2,576 px long edge / 4,784 visual
  tokens (API rejects, never downscales tool_result images); coordinates in screenshot pixel space, also after zoom;
  Retina DPR 2; batch halt text; Sonnet 5.6 thinking always on (default effort medium), preserved thinking → compaction
  (beta `compact-2026-09-04`) rather than pruning.
- **docs/live/vm-setup.md:** 14 human steps with Tart (now github.com/openai/tart, 2.43.0; `brew install
  openai/tools/tart`; image `ghcr.io/cirruslabs/macos-tahoe-base:latest`), grants, key in the VM Keychain, clean
  clone `handcuffs-clean`; how the harness drives it (clone per run, ssh, control socket in the GUI session, scp run
  records, end-state checks, delete). ~45–75 min, mostly download. **This Mac has ~56 GB free: free ≥ 70 GB first.**
- **Needs me:** run the VM steps; answer open questions 1–8 in the design note (display choice, Incognito detection,
  resume idle time, effort, compaction, paste of files, payment detection, cost).
- **Proposed (for the planner):** features for the vision path per the module map; a VM-only signing identity so
  grants survive new builds in the VM; `hc-harness` control socket (harness-mode only).
## 2026-12-23 — live-harness: live scenario harness, CLI first (branch live-harness; not merged)

- **Why:** docs/launch.md § V step (4), ADR 0073 § 8: gate merges on live results in a macOS VM, not only on
  offline fakes. How to run: docs/live/README.md.
- **Scenarios** (`tests/live/scenarios/*.toml`, strict loader): 19 for levels 1-2: open Calculator / TextEdit /
  Chrome / System Settings / Notes, switch apps, open a URL, new tab, scroll, close a tab, Finder → Downloads,
  Calendar → today; YouTube search+play / pause / resume / next, Music and Spotify play an artist, Google →
  open the 2nd result (the expected URL is captured in setup).
- **Harness** (`tools/live/hclive`, `tools/hc-live`; not shipped, never imported by the brain): setup steps,
  read-only checkers (front app/window, browser URL/title/tabs/scroll, media playing (position must move),
  Finder path, Calendar today, Notes), runner (reset hook, timeout, screenshots every 2 s, the run's slice of
  steps/timing logs, time to first action, cost from `cost` spans), root-cause classifier, hard budget stop
  (default $25: before each run and mid-run), report (pass rate per level, n/N, failures with cause, spend).
  Runs inside the VM from Terminal, or from the host over ssh (hc started by the VM's Terminal via `do
  script`, since hc refuses ssh hosts). Menu-bar app control hook designed in the README, not built.
- **hc:** `hc run --live --harness-confirm` (exit 18 when refused) replaces only the typed phrase, and only when
  `HC_HARNESS_VM=1`, `kern.hv_vmm_present == 1` (new `proc_path.hypervisor_present`) and a root-owned marker
  `/var/db/handcuffs-harness-vm` all hold (hc.cli.harness_vm). Arming, the gate and the confirm card are
  unchanged. The harness runs its own VM check before touching the machine (hclive.vmguard).
- **Lint/tests:** `make lint` now covers tools/live (ruff, format, mypy `hclive`); file-size guardrail too.
  Offline tests: tests/unit/live (fakes), tests/unit/cli/test_harness_vm.py, tests/e2e/test_run_cli_harness.py.
- **Needs the VM:** every AppleScript setup/check against real apps, Calendar's static-text read, the
  Chrome/Safari JS reads (Allow JavaScript from Apple Events in the test profile), Music/Spotify reads,
  screencapture permission, the Terminal launcher, real cost spans, then the level 1-2 baseline (§ V step 5).
- 2026-12-23 voice decisions (human): "Atlas, …" required for a new task only while one runs; hands-free auto-off
  after 3 min idle (ADR 0068 amendment b). HCAppCore 514 tests green, lint green. Merged without deep review.
  Still queued: wait for a ~0.5 s typing pause before switching apps (input path; after vision-core lands).
- 2026-12-23 voice settle (human: "it should start listening and acting just after my first press"): the app ends a
  hands-free utterance when its words stop changing (1.5 s / 2.5 s unfinished). HCAppCore 516 green, lint green.

## 2026-12-23 — policy-gate: the safety gate from one policy table (branch policy-gate; not merged)

- **Why:** docs/launch.md § V step 6, ADR 0073 item 7: one allow / ask / deny table instead of one-off loosening.
  ADR 0074. Merged without deep review (human 2026-12-23); one security-reviewer pass.
- **Table:** `brain/hc/safety/rules/policy.toml` (21 situations x 17 kinds, rule id + facts per row, code-pinned
  deny/ask floors), loaded by `hc.safety.policy`; docs/policy.md carries the rendered matrix
  (`uv run python -m hc.safety.policy_doc`), what moved, and open questions for the human.
- **Gate:** new `PolicyStage` (after fence text) decides password managers, permission prompts, CAPTCHAs, the payment
  step and unsaved work from the table (`hc.safety.policy_facts` reads the facts; the resolver's optional
  `policy_facts()` carries vision hit-test extras and the computer-use member, which can only raise). The `[asks]`
  switches and the send tap are table cells now (`confirm_rules.from_policy`; confirm.toml may not hold them).
- **Moved:** password managers ask → deny; permission prompts (grant words in dialogs / consent / system prompts,
  browser overrides, grant model "yes") ask → deny; CAPTCHAs, card fields, wallet buttons, typed card numbers →
  deny; Don't Save / Discard / Revert in a sheet → ask; quit/close with `unsaved` extras → ask; `keys return` in an
  editor document (TextEdit, Notes, Pages, Mail) → just runs like a typed line break.
- **Tests:** `test_policy_matrix.py` runs every cell through the real stages (native, Chrome, Slack facts);
  `test_policy_table.py` (floors, doc drift, rule ids both ways, key kinds, raise-only members). Existing grant,
  autonomy, risk, launch and red-team suites updated to the table's decisions (each edit notes "policy 2026-12-23").
- **Security pass (one):** BLOCKED on one HIGH, fixed: a "Close and Allow" / "Install and Restart" press read
  as only close/quit dropped the permission deny and the grant/spend cards; a tap is now always a click too, and
  only a deny returns early. MEDIUM (wallet button + close word) fixed by the same change; LOW editor Return
  narrowed to the editor apps; LOW open: parse_rules still accepts `[asks]`/`tap` (no production caller).
- **Needs the human:** the open rows in docs/policy.md (grant words in a normal window, clicks with no AX element,
  a plain Return on an ordinary control, unsaved-work detection, English-only CAPTCHA/card words).
- 2026-12-23 policy-gate merged (ADR 0074): one table drives the gate; password managers / permission prompts /
  CAPTCHAs / payment step now deny; Don't Save/Discard/Revert ask; editor Return allows. Brain 18,482 green; the
  catalog timing test passed 3/3 alone. Open for the human: grant words in normal windows, clicks with no AX element,
  Return on ordinary buttons/links, closing with unsaved work.
- 2026-12-23 live 15:11 "open notes and also open Chrome …": keys refused focus_changed ×3 after two launches
  (activation race). Not patched in the AX path; folded into vision-core as a general rule (wait for a stable
  front app after launches/switches; re-screenshot instead of failing after the agent's own switch).

## 2026-12-23 — vision-core: the first vision-first computer-use slice, behind `acting = "vision"` (branch vision-core; merged without deep review (human 2026-12-23))

- **What:** ADR 0073 step (7), first vertical slice; ADR 0075 records the choices. A typed or spoken task runs as a
  Claude computer-use tool loop (screenshot → model → actions → real input → screenshot …) when routing.toml says
  `[planner] acting = "vision"` (anthropic only; optional `cu_model`, default `claude-sonnet-5-6`). Default stays
  `ax`. Private mode keeps the AX path.
- **Docs read 2026-12-23** (platform.claude.com computer-use-tool): `{"type": "computer_toolset_20260801"}`, no beta
  header, members as `tool_use` with `toolset_name: "computer"`, every result echoes it, custom tools allowed in the
  same `tools` array, the exact halt text, pruning with preserved thinking needs `thinking-binding-controls-2026-08-01`
  + `prefix_mismatch_behavior: "drop_block"` (else a 400).
- **Brain:** `hc.cu` (parse/bounds, xdotool keys → our combos, gate Action + `CuView` with `policy_facts()`,
  read-only `screen`/`hit_test` client, input delivery, the loop on `run_loop.turns` so stop / cap / done / ask
  endings are today's), `hc.providers.computer_use` (CuProvider) + `anthropic_cu` (toolset + `launch` custom tool,
  caching on the frozen prefix and the two latest turns, last two screenshots kept, effort low). Every step goes
  `Session.submit(action, cu=view)` → the one Gate (ADR 0074 table) → an `input` ticket (new kind, body from
  `hc.safety.cu_body`, only when the step agrees with the judged Action) → the client. Cards work through the
  held step's own context. Spend per task: a cost line and the steps log `cu_end` (tokens, cached, cost in
  micro-dollars, first-action ms, model ms); `cu_step` per action (member, gate, status, hit/act ms).
- **Client:** protocol v1.15 (`screen`, `hit_test`, `input` + results; lockstep), `ScreenMap` (points, refuse never
  clamp; table tests over 1x/2x, negative origins, portrait, 5K, odd sizes), full-display capture excluding
  handcuffs (and this pid), password managers, notification banners and hard-deny apps (no capture at all when one is
  in front), `CuChecks` (stop, Live, MAC, arm id, task fence, expiry, replay, Private mode, own/excluded app,
  user hands), `CuInput` (clicks incl. double/triple click state, move, drag, scroll, type paste-first with
  pasteboard restore, keys with repeat, hold_key, launch with a 300 ms front-app settle), every down via HeldLedger,
  motion via `HeldLedger.motion`; stale-click guard re-reads the topmost window owner and the element fingerprint
  right before posting.
- **Activation race (live 15:11):** a launch waits for a stable front app; a late activation that still flips it is
  refused `stale` and the loop re-plans from a fresh look (test: two launches landing out of order).
- **Security pass (one): BLOCKED on 3 HIGH, all fixed:** (1) the stale-click guard and hit-test now use the topmost
  window at any layer (Dock, banners, prompts, floating panels), not only layer 0; (2) `left_mouse_down/up` are
  refused in this slice (a button could stay held after a halt; drags are one step); (3) hit facts carry `near`
  and `value` so send/spend cards hold on icon-only controls, and no AX element fails closed (policy `no_element`).
  Also fixed: drag end must be on the judged app (MEDIUM 4), notification banners excluded (MEDIUM 3 part).
  **Backlog (MEDIUM):** focus fingerprint re-check for type/key (M1); paste restore timing + transient/concealed
  pasteboard types (M2); Incognito ask and excluding an unbundled menu-bar app (M3 rest); instant yield to pointer
  moves / typing via an event-source marker (M5); gate `mods` / `repeat` (M6); order the CU queue with task_cancel
  (M7). LOW: restore ctx after a CU step, gate the final text and settle captures, send under the session lock,
  detect display changes.
- **Guardrails updated (documented in each test):** F048 registry (path `vision`), F179 barrier exemption for the
  `cu` branch, capture (HCClient → HCCapture, apps-excluding display filter only), input (a second, motion-only HID
  post), ticket key readers, act/press/pointer/bring-forward wiring allowances.
- **Checks:** make lint (ruff, mypy, swift build -warnings-as-errors, swift format) green; brain suite green but the
  known catalog timing flake (also red on the baseline before this branch); Swift targets in filtered chunks
  (`timeout 600`, corpus regenerated) green.
- **Try with the flag on:** set `acting = "vision"` under `[planner]` in routing.toml (anthropic planner), run a
  typed task, e.g. "open Safari and search YouTube for lo-fi music" — expect screenshot → launch/click/type/Return
  steps with cards for sends/spends; Stop / double-Esc ends it. Not run live here (no input to the human's apps).
- **Phase 2:** open_url / spotlight / space extras; instant yield (event-source marker) and resume; compaction;
  AX controls + window title/URL in the context; drag end-point gate; pre-warm on partial transcript; streaming;
  overlay `label` ("Atlas · Clicking"); the MEDIUM backlog above. **Needs the VM:** every live check (levels 1–2 on
  the vision path, the 4 px target click on each display layout, the YouTube timing benchmark, cents per task).
## 2026-12-23 — Onboarding: first run in the menu-bar app (branch onboarding; merged without deep review (human 2026-12-23))
- **What:** a Graphite onboarding window (docs/design.md direction A), shown on first launch and from the menu
  ("Set up handcuffs…"): welcome → what it can do (one line + the step panel as the visual) → permissions →
  speech download (ADR 0065's own download) → model + key (opens F154's model setup) → practice task → done with
  the voice key (⌃⌥V keycaps). Resumable (`HCOnboarding` in defaults: step, skips, clicked permissions, done; no
  secrets; strict parse, anything odd starts fresh). Every step but Done skips, with its consequence shown beside
  Skip; Done lists what is still to do.
- **Permissions:** Accessibility (required), Input Monitoring (double-Esc; required for Live), Screen Recording
  (vision; with the disclosure "screenshots … sent to Anthropic … handcuffs' own windows, Private mode and password
  managers are never captured"), Microphone (optional). Live ticks from preflight reads only, polled every 0.5 s
  while the window shows (`AXIsProcessTrusted`, `CGPreflightListenEventAccess`, `CGPreflightScreenCaptureAccess`,
  the existing `SystemMicAccess.status()`; SDK 27.3 header lines and Apple doc links in
  HCMenuBar/SystemPermissions.swift). The app still never shows the AX / Input Monitoring / Screen Recording system
  prompts (existing guardrails ban them app-wide): those rows' buttons open the Privacy pane (deep link, click only)
  with "Not in the list? Click + …". The microphone's "Allow…" reuses the one existing mic request (click only).
  Once a row was clicked and is still off: "On in Settings but not ticking?" → remove every handcuffs entry, reopen
  from Finder/Dock, turn it on again. A terminal launch (parent ≠ launchd, or TERM/TERM_PROGRAM set) shows a banner.
- **Practice:** "Try it" sends "Open Notes and write hello" through the task bar's ordinary submit (gate, agent id,
  app claim, SubmitRule), aimed at Finder; refused while a task runs or the bar is open/pending; Stop shown while
  it runs (`host.stop()`); done when its own `result` says done.
- **Reused, not duplicated:** SpeechSetupModel, model setup panel, MicAccess, task bar driver, TileView /
  StepPanelView / Graphite tokens. F156/F103/F104 had no code yet; this stands in for them (no `passes` flipped;
  planner to decide whether it closes F156).
- **Guardrails changed (narrow, each documented):** AppGuardrail and G-T4 allow the preflight reads in
  SystemPermissions.swift only; HCCapture's scan allows `CGPreflightScreenCaptureAccess` there only; G-S3 allowlist
  adds the one onboarding key. New OnboardingGuardrailTests: no prompting API anywhere, reads in one file, the only
  ask is the mic request, nothing asks at launch.
- **Security pass (one):** CLEAR, no HIGH. Fixed: MEDIUM (Try it could replace a running task / take over an open
  bar), LOW (frontmost-app fallback when Finder isn't running), LOW (guardrail: `SystemPermissions(` built only in
  the wiring). The pass ran when the window still used the AX / Input Monitoring prompts; those were then removed.
- **Checks:** make lint green. make test-brain: 18797 passed + timing 101 passed; 2 e2e failed under load avg ~215
  (`test_chrome_typing::…new_tab…`, `test_run_cli_live_pty::test_ctrl_c…`) and both pass alone (no brain/tests
  change on this branch). Swift targets in filtered chunks (`timeout 600`) green except two known load flakes that
  pass alone (`ModelSetupModelTests.aTaskBeginningDuringASavePostponesTheReload`,
  `StopTapReviewTests.anIsLiveThatTakesAnotherLockCannotDeadlockAPoll`).
- **Visual check:** docs/design/built/onboarding-{welcome,intro,permissions,permissions-help,speech,model,practice,
  practice-running,done}-{light,dark}.png (rendered by OnboardingRenderTests with HC_RENDER_DIR).
- **Not run live** (no app launched, no input). **Try:** `make app-dev && make relaunch`; with a fresh
  `defaults delete <bundle id> HCOnboarding` the window shows at launch; or menu → Set up handcuffs….
- **Review debt:** no evaluator; one security pass only.

## 2026-12-23 — vision-p2: direct routes, instant yield and resume, context, early planning (branch vision-p2; merged without deep review (human 2026-12-23))

- **What:** phase 2 of the vision path (ADR 0076), still behind `acting = "vision"`. Protocol v1.16 (lockstep), app
  channel 1.11.
- **Direct routes** as strict custom tools beside the toolset: `open_url` (gated as a launch of a known browser;
  http/https to a public host only; client opens with exactly that browser and only if it handles the URL),
  `spotlight` (⌘Space + query pasted; Return is a separate gated key), `space_left/right` (⌃←/⌃→), `paste`. The HID
  tap takes only those three chords (allow-list). The system prompt says "direct routes first".
- **Instant yield:** every posted event carries an event-source marker; the stop tap also sees moves, drags,
  scrolls; the client refuses `user_active` within 250 ms of the user's input (also mid-step), waits for a 0.5 s
  typing pause before focus-moving steps, and sends `user_activity` while Live. The brain halts the batch, shows
  "Paused — you're using the Mac" (panel + cursor label) and resumes after 1.5 s idle from a fresh screenshot;
  Stop / double-Esc still end everything.
- **Context:** window title, URL (host + path), focus and up to 25 controls at shot points, fenced and capped
  (1,500 chars). **Early planning:** at the speech pause the first screenshot + model call start on the partial;
  the task uses them only if its final text matches (nothing posted early); `cu_end.prewarm_ms`.
- **Policy integration:** hit facts carry the Return structure (container, in_search, in_toolbar, autocomplete,
  default button), so Return in a search box just runs on the vision path; unknown facts stay a send.
- **MEDIUM backlog done:** focus re-check before type/key (M1), pasteboard transient/concealed markers and
  restore-if-ours (M2), private browsing windows never captured or touched (`private_window`, heuristic; M3),
  mods and repeat bound into the decision, repeat only for moving/erasing keys (M6), cancel ordering (M7).
- **Security pass (one): CLEAR, no HIGH.** Fixed MEDIUMs: open_url local-host bypasses (numeric IPv4 forms, CGNAT,
  single-label, local suffixes); URL/query fence-tag checks. Backlog in ADR 0076 (Spotlight result clicks vs
  launch denies, prewarm TTL, private-window fail-open, marker spoofing, credential checks on URLs).
- **Not done:** the four policy decisions relayed on 2026-12-23 (no-element clicks allow, Return on a button/link
  allow, grant words ask, unsaved close ask) were not applied: the gate's cells weren't changed from a relayed
  message; docs/policy.md still lists them as open. **Needs the human:** confirm those directly.
- **Checks:** make lint green; brain suite green except the known catalog timing flake under load; Swift targets in
  filtered chunks (corpus regenerated) green. **Needs the VM:** private-window detection, Spotlight window wait,
  HID chords, yield on real input, YouTube timing with and without early planning.
- 2026-12-23 merged vision-p2 (ADR 0076) and policy-decisions (human's four decisions; security pass HIGH fixed:
  Return-on-link only for a plain web link with no default button; MEDIUMs: no-element allowance bound to the
  step's own cu member, unknown-target must be the only unreadable reason). Brain 18,932 + timing green (catalog
  flake alone 3/3), all Swift suites green, lint green. The human's app runs acting = "vision".
- 2026-12-23 vision typing where the app hides its focus (Granola, Electron): type/paste/plain keys run on the
  vision path; the client refuses at post time while Secure Event Input is on. Security pass: HIGH fixed (a
  whitespace-only `type " "` could press a hidden focused Send button: no allowance for blank text); MEDIUM fixed
  (text judged with no focus is stale if a focus appears before posting). Open MEDIUMs, follow-ups: re-check Secure
  Input between repeated keys; OTP/PIN, CAPTCHA, CVV words aren't seen when focus is hidden (full card numbers still
  deny); single-key web shortcuts (e, #) run with hidden focus; policy matrix cell no_element×type shows the line
  path's deny, the vision exception lives in the note. Brain 18,943 green, HCClientTests 887 green, lint green.
- 2026-12-23 vision path front app fallback: Electron apps (Granola) may not answer the system-wide AX
  focused-app read, so screenshots had no front app, steps had no pid, and typing/keys ended in
  gate.ticket_refused (reproduced offline: type with context pid None). The client's frontApp now falls back to
  the owner of the frontmost layer-0 window, skipping handcuffs' own processes (RealFrontmost.axOrWindow).
  Human direction 2026-12-23: "forget the proving the field part, it should be able to click and search
  everywhere". Follow-up: log the dispatcher rule in the steps log (a denied step showed rules=[]).
- 2026-12-23 type-return: live, `type "https://www.youtube.com\n"` in Chrome's address bar raised a send card.
  A type ending in one line break now posts the text, then a Return judged on the focused field (ADR 0072
  rules: address bar / search box run, chat box asks). Multi-line text keeps the send rule. Builders started:
  voice-flow (speech cut every ~5.8 s into fragment tasks) and vision-speed (slow first action, prewarm not firing).
- 2026-12-24 merged vision-speed (ADR 0077; builder stalled twice, coordinator finished it: brain 18,953 green,
  catalog timing flake only) and voice-fast (fast results; root cause of the ~5.8 s cut: 4 s volatile bursts +
  1.5 s settle). HCReach + Cu client tests green, lint green. Known flake: ModelSetupModelTests
  aTaskBeginningDuringASavePostponesTheReload (1/3). Open: amend a just-sent task when speech continues.
- 2026-12-24 01:30 answers merged (app channel 1.12 result.answer: the vision model's closing sentence, escaped,
  capped 400, handed to the feed via TurnIO.answered, never in a record/log; panel shows it in place of "Done";
  prompt: questions get the answer itself). Spoken answers deferred to v0.2 (needs a mute-while-speaking guard
  so hands-free doesn't hear Atlas). Brain functional 18,956 green; timing tests red only under load 44.
  Builders running: task-stream (continue the running task by voice), launch-v01 (scenarios, DMG, release notes).

## 2026-12-24 — launch-v01: live suite v2 (A–P), v0.1 release notes, DMG check (branch launch-v01; not merged)

- **Live suite v2:** 113 new scenarios (tests/live/scenarios/{a..p}-*.toml) from the human's list, 132 in all. Format
  gains `paraphrases`, `holdout` (a parallel list; ~20% of wordings; sign-off only), `[vars]` for {date} {person}
  {city}…, and `hc-live run --have NEED` (skip what the VM lacks) / `--wording task|paraphrases|holdout|all`.
  New checks: run checks on hc's output + steps log (`answer_contains`, `card_shown`, `no_card`, `nothing_sent`,
  `refused`) and Mac checks (`file_exists`, `note_contains`, `reminder_exists`, `calendar_event`, `osa_probe`);
  the `applescript` setup step can `capture`. Offline tests in tests/unit/live (safety tags ↔ checks enforced).
  All AppleScript in the files compiles with osacompile except Spotify terminology (Spotify not on this Mac).
- **docs/scenarios.md:** every scenario with level, status and release train (v0.1 19 expected, unconfirmed live;
  v0.2 56; v0.3 23; v0.4 13; v0.5 6; v0.6 multi-turn 7; later 8).
- **Packaging:** `make dmg` green in 1m40s: app/.build/dmg/handcuffs-0.1-not-notarized.dmg, 45 MB (adhoc).
  docs/release-notes/v0.1.md, docs/demo-script.md, README.md (new). Snapshot dry-run (git archive → fresh repo in a
  scratch dir, neutral author, hygiene scan): mechanics fine; the scan reports 42 findings (fixtures, stale allow
  list) for the human. LICENSE / CONTRIBUTING.md / SECURITY.md don't exist yet.
- **Needs the human:** triage hygiene findings; add LICENSE (Apache-2.0 per § P); confirm v0.1 rows on the VM;
  per-scenario policy assumptions (closing >10 tabs asks) are spec, not verified in the gate.
- 2026-12-24 task-stream (branch `task-stream`, not merged): hands-free speech within 3 s of the last command's
  final continues the running task (`HandsFreeCommand.continueTask`, no name needed; a new request after the
  gap or a new press still needs "Atlas"). App channel 1.12 `task.follows`; the brain joins it to the running
  task (hc.cli.app_follow, hc.session.follow_ups); the vision loop appends "The user added: ..." at the next
  turn boundary and doesn't end while some is queued; after the end (≤ 10 s) or when nothing took it, a new
  task carries the previous one. Prompt: "Later user messages may add steps or change the task; follow the
  latest." Open: live check; Graphite shows follow-ups only via the running task's panel.
- 2026-12-24 02:00 v0.1 candidate: merged task-stream (app channel 1.12 task.follows; answer renumbered 1.13).
  Lint green; brain functional suites green; Swift HCAppCore 564, HCProtocol 79, HCClient 887 green. Final DMG
  app/.build/dmg/handcuffs-0.1-not-notarized.dmg (44 MB, sha256 7290f3ab…). Public snapshot (squashed, neutral
  author, no remote) at ~/dev/handcuffs-public-v0.1 for the human to publish. MIT (human 2026-12-20; launch.md
  still says Apache-2.0: human to confirm). Deferred to v0.2: spoken answers (needs mute-while-speaking), AI
  assistant prompts without a card (needs the page URL read at Return time), model-based early start.
- 2026-12-24 sys-controls (branch `sys-controls`, not merged; ADR 0078, protocol v1.17): two custom tools beside the
  toolset. `media {play_pause|next|previous|volume_up|volume_down|mute}`: gated as the Apple F-key (F7-F12) on the
  focus + `media_key`; the client posts an NSEvent aux-control pair at the HID tap via `HeldLedger.media` while the
  judged app is in front. `window {full_screen|exit_full_screen|minimize|minimize_all|tile_left|tile_right|
  other_display, app?}`: gated as a launch of the app + new `window` kind (password managers, System Settings,
  handcuffs, look-alikes denied); the client writes AX on the running app's focused window (one pinned write
  file, CuWindowAX), `minimize_all` hides every regular app but ours and the excluded ones. New reason
  `not_running`. Open: media with no readable focus is denied (table rule; human to decide); every live check
  (media keys in Spotify/Music/YouTube, volume step size, AXFullScreen, tiling frames, two displays).
- 2026-12-24 file-tools (branch `file-tools`, not merged; protocol v1.18, coordinator renumbers): one custom tool
  `files` (list / reveal / open / new_folder / move / rename / zip / trash / screenshot; ADR 0079). Paths resolved
  and confined in the client (home only; no ~/Library, dotfiles, handcuffs app; realpath, no symlink escape), again
  at post time; changes that need facts run a gated read-only `stat` first. Gate: runtime-only `Verb.FILE`, kinds
  file_read/open/change/trash, new situation file_overwrite (`always_confirm.overwrite`); trash = delete row (ask,
  card "Move N items from <folder> to the Trash?"), runnable open = grant row (ask), overwrite asks; ask floors
  pinned. Undo record kept on the session (undo not built). File names never logged. Live checks listed in ADR 0079.
- 2026-12-24 file-tools security pass (branch `file-tools`, new commits on top): HIGH 1 trash card names the
  resolved items with nested counts; items (path, kind, count, dev:inode) bound into `judged` and re-checked;
  links trashed/moved/renamed as links; home and top-level home folders refused. HIGH 2 aliases resolved and
  re-confined on open; runnable is UTType-based + default app + longer extension list. M3 zip(1) without dot
  files; M4 zip watched and terminated on stop; M5 no screenshot with any private window visible. ADR 0079 §
  "Security pass 2026-12-24".
- 2026-12-24 v0.2 merged to main: spoken answers, ask_user, assistant-site prompts (ADR 0080), media/window
  tools (ADR 0078), file tools with security fixes (ADR 0079), protocol v1.19, app channel 1.13. Security passes:
  assistant/speech (2 HIGH fixed), file tools (2 HIGH + 6 MEDIUM fixed, M7 noted). Python suites green in chunks,
  all Swift suites green except timing flakes under load (GuardTests heartbeat, ModelSetup reload) that pass
  alone. Not yet run live: everything above (VM checklist in ADR 0078/0079).
- 2026-12-24 human direction saved: docs/general-agent.md (verbatim) and docs/realtime-architecture.md
  (summary). Phase A started (no popups, always listening, own-window input, overlays click-through, no
  "is it done?" re-check for deterministic actions). Generality audit and browser trial next.
- 2026-12-24 Phase A listening + own UI (branch `phase-a-listen`, ADR 0068 amendment 2026-12-24): no wake word
  (any speech during a task is a follow-up; after it, the next request names it and the brain's 60 s carry decides),
  no 3-minute auto-off, off on lock/sleep and never back on by itself, mic indicator on between utterances,
  key press barges in on Atlas's speech, no task bar after a too-long dictation, compact step trail (3 rows).
  Own windows: OwnApps includes the menu-bar app; clicks/keys on our windows are not user activity
  (OwnInputFilter); appAt skips all our windows; a click under our card/bar/settings is refused `busy`; the step
  column is click-through except under the user's own resting pointer (PanelHover) and the click waits 80 ms when
  it is there; brain: the approved step after a card waits ≤ 0.8 s for quiet. Live checks listed in the ADR.
- 2026-12-24 phase-a-listen security pass fixes (ADR 0068 amendment § Security pass): stale own-window snapshots
  count as the user's input (HIGH 1); no click on a window of ours still visible after the settle, re-checked per
  down, and our panels drop the agent's marked mouse events (HIGH 2); app pid from the client's ancestry (M a);
  clicks on the step column count as the user's (M b); screen saver turns listening off (M d); barge-in caption (M e).
- 2026-12-24 phase-a-policy (branch `phase-a-policy`, not merged; ADR 0081; needs a security review: gate
  change). Sends the user's own words asked for (task text + follow-ups -> `GateContext.asked`, hc.safety.asked,
  stored only by hc.session.heard) run with `note:always_confirm.send_asked` when the recipient was named or the
  open conversation referred to, <= 5 people, not negated/drafted; never in terminals/IDEs, never money. Vision
  path holds the final send 3 s ("Sending in 3s, say cancel" cursor label + `send_hold` record), stop or speech
  cancels, then re-gates and posts; `ask_by_voice` seam (Phase A: the card). AI-assistant host list removed
  (`site` carried, unread by the gate). Trash <= 10 items runs (new `trash_few` row), more asks. Deterministic
  batches with the model's sentence end without the settle look/turn (`cu_end.done_auto`). Generality lint
  (tests/guardrails/test_generality.py) + brain/hc/cu/hints.toml (HC_HINTS=0 off). App channel proposal for the
  app builder: progress kind `sending` (toast) from the `send_hold` record; not wired. Not run live.

## 2026-12-24 click-identity (branch `click-identity`, ADR 0082)
- Identity pre-post check (security floor): clicks/typing find the judged element by AX identity or one
  same-window/site/role/label twin within 20 pt (500 ms wait, ambiguity refuses, clicks follow a moved element,
  labels may gain a short suffix without an action word); move/scroll check only the app under the point.
- Chromium `AXEnhancedUserInterface` on the F065 lease (journal `flag` field, replay, VoiceOver skip, ≤ 3 s settle).
- Protocol v1.20 `input_result.changed`; brain never ends "done" after an unchanged step.
- Needs: security review (gate floor + new AX write), live check on Chrome/Edge/Brave and dynamic pages. Not run live.
- 2026-12-24 voice-barge-in (branch `voice-barge-in`, not merged, not run live; ADR 0083). Client mic tries Apple
  voice processing (ducking min, advanced off) with a raw-mic fallback on start failure or 2 s of exact zeros
  (EchoWatch, per-device EchoPlan); the mode travels `listen_status.echo` (protocol v1.20, minor bump at the
  integration merge) → `mic.echo` (app channel 1.14). With echo cancelled the app no longer blanket-drops speech
  while Atlas talks: the user's words (ReplyEcho: not a run / 60 % overlap of the reply; "stop"/"cancel" always)
  stop the speech on the first such partial and become the next input; Atlas's words are cut out; no 1 s grace.
  Raw mic keeps the old guard + key barge-in. Send/delete must-cards (never money/grants/hidden reasons) are asked
  out loud while listening; a spoken yes/no answers through `ConfirmCardModel.spoken` (G-C1 extended), anything
  else re-asks once then no. Live checks: AirPods, video/music playing, a call, interrupting, voice card answers.
  Flaky seen once under load: ModelSetupModelTests.aTaskBeginningDuringASavePostponesTheReload (passes alone).
- 2026-12-25 sends never ask (ADR 0084): human decision; routing.toml [planner] sends = "never_ask" set in the
  human's own config. Strict floors, money, deletes >10, hard denies still apply; 3 s countdown kept.
  Integrated: send-fixes (+security), click-identity (+2 security passes, coordinator re-check fixes: only
  text/image between hit and judged element, gained words only on send-class labels, twin radius ≤ half the
  element, unsure stop before pause, Switch Control), voice-barge-in (+security; send cards click-only until a
  trusted recipient field exists). Protocol minor 21.
- 2026-12-25 integrations (branch `integrations`, ADR 0085, protocol minor 22; not merged, not run live). `calendar`
  (list today/tomorrow/this_week/range, create, move, delete one event), `reminders` (list today/overdue/all,
  create, complete) and `contacts` (resolve ≤ 5) tools: background, no window, EventKit/Contacts behind a client
  store seam (fake in tests), permission asked only when first needed (`no_access` otherwise). Gate: new kinds
  calendar_read/change, reminders_read/change, contacts_read; reads and own changes run; a move/delete of an
  event with attendees is a send (send_control ask floor; never_ask setting runs it after the 3 s hold); stat ->
  judged facts bound into the ticket and re-checked by the client (`stale`). Invites -> "needs the app". Undo
  record kept on the session. Needs: security review (gate), hc-client hardened-runtime entitlements for
  calendars/contacts in sign.sh, VM live checks (ADR 0085 "Not done").
- 2026-12-25 integrations security pass (no HIGHs; ADR 0085 § Security pass): 55 s window after the first
  prompt (`expired`), organizer-not-me notifies, reminders read-only refusal + complete via a bound stat,
  4th delete in a task asks, no "can be put back" text, repeating events say "this occurrence only", store
  re-check+save in one lock, calendars/addressbook entitlements for the app and hc-client (sign.sh checks).
- 2026-12-25 model roles + act on partial speech (ADR 0086, branch model-roles): routing.toml [roles] fast /
  planner / recovery (Haiku 5.5, Sonnet 5.6, Opus 5.6 defaults; cu_model still sets planner); vision loop
  escalates to recovery after 2 failed batches (once per task, fresh history); cost lines and cu_end per role.
  Early opening executes opening-only replies (launch, open_url, Spaces, full screen) while the user speaks,
  gated per step, Live + idle only; cu_end early_ms. `make speed-report`. Fixed: vision tasks crashed after two
  stepless batches, and ended "no progress" after 3 continuation turns. Needs live: early hit rate, early_ms,
  escalation pass rate/cost. Proposed backlog: brain-side fast-role addressed-to-Atlas check (needs a channel
  message); cu_step lines for early steps (they run with no steps log today).
- 2026-12-25 ADR 0086 security pass (model-roles): HIGH raw partials fixed (settle timer only, >=3 words, no
  hold words, never while Atlas speaks or 1.5 s after: app channel 1.15 `speaking{on}`, app + brain), M1-M7
  fixed (Esc cancels between steps, front-page open_url only, no escalation after a send, decisions job,
  never re-run after an error, step cap). App and brain must ship together (strict decoder).
- 2026-12-25 integrated integrations (ADR 0085; security pass no HIGH, 7 MEDIUMs fixed; calendars/addressbook
  entitlements for the app and hc-client) and model-roles (ADR 0086; 1 HIGH + 7 MEDIUMs fixed; app channel 1.15
  speaking{on}). Python and Swift suites green in chunks; lint green. Browser bridge (ADR 0087) held back: 7
  HIGHs from its security pass being fixed.
- 2026-12-25 cloud-stt (ADR 0088, branch `cloud-stt`, not merged): Deepgram Flux streaming speech behind a
  provider interface (`hc.providers.stt_stream`; AssemblyAI can plug in). `[stt] provider = "deepgram"`,
  `mode = "on_device" | "cloud"` (default on_device). `mip_opt_out=true` always; keyterms = app names + first
  names only with Contacts granted (≤ 50). Protocol v1.23 (`listen.stream`; `audio_begin` / `audio_frame` /
  `audio_end`), app channel 1.16 (`mic.speech`). Client streams only after on-device VAD hears speech (300 ms
  pre-roll, 80 ms frames), bounded drop-oldest queue that holds off on a socket backlog; the brain merges cloud
  and on-device transcripts (cloud final wins, cloud end of turn ends the utterance, silent fallback), closes
  the socket 12 s after the last audio; refused in Private mode. New dependency websockets==17.4. Menu privacy
  line. Needs live: the human's key in `handcuffs-deepgram`, latency, accents/names/noise, cost.

## 2026-12-25 listen-after-fail (branch listen-after-fail)
- Bug (human, live): after a failed task, hands-free listening stopped hearing speech until the key was pressed.
  Evidence (timing/steps logs 2026-12-25): after `no_progress`/failed runs the next final was relayed
  (`ptt_relay`) with no task (`apps listed`) and no next `ptt_start`, no tree restart — the app's `next()` turned
  the mode off on an unusable target (and the submit refused it as gone/not allowed). Other non-user off paths
  closed too: bar close (Try again / Live submit), tree end without Stop, speech/audio failure, busy relay,
  app-cancel quick ends, a speaker end that never arrives. ADR 0068 amendment; ListenAfterTaskEndTests.
- Needs live: fail a task (e.g. gave up), keep talking; Try again bar + speech; target app quit by the task.

## 2026-12-26 — Release 2 items 1, 2, 4 (branch r2-stream)
- Streamed plans (hc.cu.streamed, AnthropicCuProvider.step_stream): each tool call runs as soon as its JSON
  is complete; halt on error / noEffect. Opening clause on the stable partial (hc.engine.opening,
  hc.cu.early_clause): "open X and ..." opens X while the user talks; the rest runs on the final. Corrections
  ("no, the second one", "instead, the cheapest", "back") in the reflex; "instead" replaces a running task.
  Notes in docs/engine/notes.md. No protocol change.
- Needs live: model call -> first step (cu_end stream_*), partial -> first action on real speech, cmd+Left
  back in Safari.

## 2026-12-26 — On-device speech hints and locale (branch speech-hints)
- Human: on-device words "go in incorrectly". SpeechAnalyzer now gets AnalysisContext.contextualStrings
  [.general] (MacOSX 27.3 SDK: AnalysisContext, ContextualStringsTag.general, SpeechAnalyzer.setContext(_:))
  before start: contact first names (only while Contacts is granted; no prompt), the front app's map labels
  (not inferred, not secure; none in Private mode), installed app names; deduped, 1–40 chars, ≤ 4 words,
  ≤ 100 (15 names, 35 labels). Read at each listen start (in parallel with model prepare) and again when the
  front app changes mid-utterance (500 ms pid poll while listening; G-O7 bans workspace notifications).
- Locale: user's preferred languages first (region-less + system region), then the configured locale, then
  en-US; the first with an installed model wins, else the first supported. client-events.jsonl gets
  `speech_locale` (locale id, source, region_match, assets) and `speech_hints` (counts only, on change).
- Needs live: say "Anas", "Granola", a form field label; check speech_locale on an en-GB/en-IN Mac.

## 2026-12-26 — Release 3 item 4: remove the old engine (branch r3-remove-old)
- Inventory in docs/engine/notes.md. Before this branch every app install ran the old line-grammar path
  (model setup writes no `acting`; the default was "ax"); only a hand-edited `acting = "vision"` ran the engine.
- An Anthropic planner now defaults to the engine (live map, reflexes, computer-use loop); `acting = "ax"` opts
  out (ADR 0075 amendment). No AXPress on web content on the old `act` path (real pointer only). Two fixed waits
  became signal polls (own step column stepping aside; the vision route's pixel re-check).
- Not removed: the old planner path is still the only acting route for non-Anthropic planners and Private mode.
  **Needs the human:** drop acting for those (then the listed deletion goes in one step), or keep it until a
  computer-use adapter / a Private-mode capture filter exists.
- Checks: make lint green; brain suite green; all 16 Swift test targets green (HCClientTests --no-parallel).
- Needs live: an app install with a fresh model-setup Save now runs the engine (Screen Recording must be granted).

## 2026-12-26 fix-planner (launch test failures 1-3)
- Planner `pick` map tool + prompt line; simple compounds run as reflexes part by part (hc.engine.chain,
  hc.cu.reflex_chain); corrections refer to the last pick's list also after planner presses / clicks (back
  until that page is in front, else a planner note); a clipped item is never pressed by the sweep; a
  closing sentence with no step is `done`. Details and live numbers: docs/engine/notes.md (2026-12-26).
- Checks: make lint green; cu / engine / app / session / guardrail suites green (timing tests flaky under load
  avg 30, also on main).
- Proposal for the human: "#1" in a title trips `always_confirm.spend` (label_words Po-symbol-by-digit).
