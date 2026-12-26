# Protocol changelog

Major version `v` lives in every message envelope (plan.md section 3). Additive changes bump the minor here and add golden fixtures.

## v1 (unreleased)
- Envelope schema (`schema/envelope.schema.json`, F001): `v` const 1, `id` `msg_…`, closed `type` enum of 20 types, `agent` `agt_…` (reserved `agt_session` for session-level messages), `ts_ns` uptime ns (Int64), `body` object; `additionalProperties: false`.
- Golden fixtures: `fixtures/envelope/{valid,invalid}/` (envelope only), `fixtures/valid|invalid/` (per-type, F002). All valid fixtures are canonical JSON.
- Known tension: the closed `type` enum plus `additionalProperties: false` means an older v1 peer rejects a new message type. Adding a type therefore needs the `hello` capability exchange (each side sends only types the peer listed) or a major bump.
- Per-type schemas (F002): `schema/defs.schema.json` (shared defs + one body per type), `schema/messages/<type>.schema.json` ×20, `schema/message.schema.json` (`oneOf` any message). Every object closed, every property required (null for absent), every integer bounded, every string length-bounded, no floats.
- Patterns end with `(?!\n)$` (envelope too): Python `re` lets `$` match before a trailing newline. Peers must use whole-string matching.
- Handshake direction: client sends `hello` (token, permissions, capabilities); brain answers `hello_ok` (types, `ticket_key`) or `hello_err`. Both carry secrets and are never logged.
- `act` and `bring_forward` carry `decision_id` so the client can recompute the gate ticket (plan § 4.3). Decision for F037: bind app bundle/pid, `live` and agent into the ticket as well.
- Evolution rule: a sender only uses fields introduced in minor N if the peer's `minor` ≥ N (closed bodies reject unknown fields). Known upcoming minor: observation images (Phase 3).
- Known schema/model differences (both in the safe direction; peers must reject both): whole-number floats such as `1.0` in integer fields (JSON Schema counts them as integers; strict models and the canonical-fixture check reject them) and lone UTF-16 surrogates in strings (jsonschema accepts; models reject). Everything else is held equal by `tests/contract/test_wire_differential.py`.
- `codec.parse` raises only `ValueError`s: `WireDecodeError` (bad JSON, too deep, huge integers, bad UTF-8, duplicate keys) or `pydantic.ValidationError`.
- Swift client codec (F003, `app/Sources/HCProtocol`): strict parser (duplicate keys, floats, ints outside Int64, lone surrogates, bad UTF-8, BOM, depth > 64 rejected), a JSON Schema validator over a bundled byte-for-byte copy of `schema/` (drift fails `tests/contract/test_swift_schema_copy.py`), typed models, and a canonical writer identical to Python's `json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False)`. The client accepts exactly one canonical-style line: one JSON object, then at most one `\n`; no leading or trailing whitespace, no `\r`, at most 4 MiB including the `\n`. Floats and out-of-range integers in a message are reported by the schema stage (`type`/`minimum`/`maximum`) and never reach the models.
- `transcript` semantics (F093, wording only, no minor bump): agent `agt_session`; one utterance id per push-to-talk; partials (`is_final: false`) carry the running text with non-decreasing `audio_end_us`; then exactly one `is_final: true` per utterance (empty text when nothing was said); `audio_end_us` is audio time from the utterance's first sample. New golden fixtures `transcript--partial`, `transcript--empty-final`.
- Stop tap semantics (F035, wording only, no minor bump; ADR 0020): `stop_tap` in `hello.capabilities` means the client's stop tap was healthy when the hello was built; every client heartbeat's `tap` is the current state (`ok` / `unhealthy` / `absent`); a brain treats a client `tap: null` as `unhealthy`. A tap lost during Live is told as `stop{source: permission_lost}`.

## v1.1 (F136, ADR 0023)
- Versioning is lockstep: brain and client ship together in one app, so both sides move to minor 1 together. The brain answers a hello whose `minor` differs with `hello_err version_mismatch`; the client fails `start()` with `.versionMismatch` on a `hello_ok` whose `minor` differs. There is no compatibility path for other minors. Golden `hello` / `hello_ok` fixtures now carry `minor: 1`.
- Directions fixed: `arm` and `disarm` are brain→client only (they were wrongly listed client→brain in the brain's filter and in Swift `Bridge.clientToBrain`). Wire directions (all 21 types) live in `brain/hc/wire/directions.py` and Swift `HCMessageType.clientToBrain` / `.brainToClient`; after the handshake each side sends and accepts only the non-hello types (18). The brain's `send` is an allow-list.
- New type `arm_result` (client→brain, `agt_session`): `{"reply_to": "msg_…", "status": "armed" | "refused", "reason": null | "stop_tap_unhealthy" | "secure_input" | "stopped" | "not_trusted" | "unavailable"}`. `reply_to` is the envelope id of the `arm` it answers (new `$defs/message_id`); `reason` is `null` iff `armed`; never free text. Fixtures: `arm_result--armed`, one `arm_result--refused-<reason>` per reason, and seven invalid ones.
- Fail closed: the brain is armed only after a matching `arm_result{armed}` within 1 s of starting to send `arm`, with no stop in between. No answer, a late answer, a wrong `reply_to`, a send failure or a stop is refused; a brain-side refusal after `arm` was sent is followed by a best-effort `disarm`. The brain sends `arm` only to a client whose hello lists `arm_result` (defence in depth).
- `observation` elements gain a required `container`: `"none" | "sheet" | "dialog" | "popover"` (F137, ADR 0025), the element's nearest modal container from the client walk (no new AX read). `none` only under a root `AXWindow` whose subrole is exactly `AXStandardWindow`, with no `AXSheet`, `AXPopover` or web dialog (`AXApplicationDialog` / `AXApplicationAlertDialog`) above it; any other root is `dialog`. No separate minor bump: under lockstep the client and brain ship together, so the required field rides F136's v1.1. New golden fixtures `observation--sheet`, `observation--container-{null,unknown,missing}`.

## v1.2 (F179, ADR 0031)
- Lockstep minor 2 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 2`. A minor-1 peer is refused with `version_mismatch` / `.versionMismatch`, as before.
- `observation` gains a required `app_language`: the target app's own UI language as the client resolved it (its bundle localizations against the per-app, else global, `AppleLanguages`), or `null` when unknown (not reachable, Electron, unreadable bundle or preferences, or preferences changed after the app launched). Schema: a string of at most 64 characters with no control characters, or `null`. The schema is loose on purpose: the brain (`hc.core.language.app_language`) decides what counts as a language and treats anything else as `null` (non-English to the gate, fail closed). A body without the key is invalid (closed bodies), so the observe fails closed.
- Fixtures: every valid `observation*` carries `app_language` (`"en"` when reach is ok, else `null`), new `observation--app-language-{de,null}`; invalid `observation--app-language-{missing,too-long,control,number,newline}`.

## v1.3 (F049, ADR 0033)
- Lockstep minor 3 on both sides; golden `hello` / `hello_ok` carry `minor: 3`. A minor-2 peer is refused with `version_mismatch` / `.versionMismatch`.
- `act` gains three required fields, all covered by the gate ticket: `arm_id` (the envelope id of the `arm` the client accepted; tickets from another Live period are refused), `expires_ns` (mach uptime ns, the `ts_ns` domain; the brain mints with a 2 s TTL and the client refuses after it, or when it lies more than 2 s ahead) and `focus_fp` (the focused row's fingerprint the gate judged, or `null`; the client compares it before every key).
- `bring_forward` gains `arm_id` and `expires_ns` (same rules).
- `refusal_reason` gains `expired`, `replayed`, `busy` and `private_mode`, and so does `act_result.reason`'s inline enum. `bring_forward_done.reason` widens too (it references `refusal_reason`).
- `hello.capabilities` gains `test_harness`, advertised only by a client built with `-D HC_LIVE_HARNESS` (tools/live_harness); `hello_err.code` gains `test_client`, the brain's refusal of such a client unless it was built for the harness.
- Fixtures: every `act*` and `bring_forward*` carries the new fields; new `act--keys-focus-fp`, `act_result--refused-{expired,replayed,busy,private_mode}`, `bring_forward_done--refused-expired`, `hello--test-harness`; invalid `act--{arm-id-missing,arm-id-bad-pattern,expires-negative,expires-over-int64,focus-fp-bad,focus-fp-missing}`, `bring_forward--{arm-id-missing,expires-missing}`. The ticket golden is regenerated with the new fields.

## v1.4 (F050/F051, ADR 0038)
- Lockstep minor 4 on both sides; golden `hello` / `hello_ok` carry `minor: 4`. A minor-3 peer is refused with `version_mismatch` / `.versionMismatch`.
- `observe` gains a required `step` (boolean). `false`: the turn's own observe (and `hc observe`, and every re-plan turn). `true`: the brain's fresh look right before an act step in armed Live (and F179's re-check after a wait). The client answers a step observe like any other but leaves its act-path records of the turn's observation as they were: the `StepRecords` entry (frontmost pid, window bounds) and the verified pid and launch date. Only its gen counts toward the highest gen issued. So ladder rows 10-12 keep comparing against the turn, and an app switch or a relaunch between the turn and the step is still refused.
- Fixtures: every `observe*` carries `step` (`false`); new `observe--step`; invalid `observe--step-missing`, `observe--step-string`.

## v1.5 (F053, ADR 0037)
- Lockstep minor 5 on both sides; golden `hello` / `hello_ok` carry `minor: 5`. A minor-4 peer is refused with `version_mismatch` / `.versionMismatch`.
- `bring_forward` gains a required `hold` (boolean), covered by the ticket MAC. `true` (the brain always sends it): after the target came forward, the client keeps it in front and records the hold instead of restoring home at once; any other outcome restores at once, as before. The ticket golden (`fixtures/tickets/golden.json`) is regenerated with `hold`.
- New type `bring_back` (brain→client, agent-scoped, never `agt_session`): `{"action_id"}`, the action whose hold ends. No ticket: it can only return focus to the home app the client itself recorded, and only while the target it brought forward is still front.
- New type `bring_back_done` (client→brain, agent-scoped): `{"action_id", "status": "restored" | "left_alone" | "none", "reason": "user_moved" | "secure_input" | "home_gone" | "unknown_front" | null, "return_us": count | null}`. `reason` is non-null iff `left_alone`; `return_us` is non-null iff `restored`; `none` means no matching hold. No bundle ids anywhere.
- Wire directions now cover 23 types (post-handshake 20). Fixtures: `bring_forward*` carry `hold`; new `bring_back`, `bring_back_done--restored`, one `bring_back_done--left-alone-<reason>` per reason, `bring_back_done--none`; invalid `bring_forward--hold-{missing,string}`, `bring_back--{agt-session,extra-field}`, `bring_back_done--{left-alone-no-reason,restored-with-reason,restored-no-return,home-bundle}`.

## v1.6 (F058, ADR 0041)
- Lockstep minor 6 on both sides; golden `hello` / `hello_ok` carry `minor: 6`. A minor-5 peer is refused with `version_mismatch` / `.versionMismatch`.
- `failure_reason` (the reasons a `failed` `act_result` may carry) gains `mismatch` and `stale`:
  - `mismatch`: the text write happened and the field changed, but not to the expected value (byte-exact UTF-16 compare). Retry owners must re-observe first.
  - `stale` (already a refusal reason): the field or its selection changed between the client's plan and the text write, or the re-read right before the write failed. No text was written (`act_us` is `null`); at most the caret moved.
  - `no_effect` is kept for an ignored range write (no text written, `act_us` `null`) and for a text write that read back unchanged (`act_us` set). F184's keystroke fallback keys only on the second.
- `refused` still takes only refusal reasons, so `refused` with `mismatch` is invalid. `readback` stays `null` on every insert result.
- Fixtures: new `act_result--failed-mismatch`, `act_result--failed-stale`; invalid `act_result--refused-mismatch`. `act_result--failed-refusal-reason` now uses `not_armed`, because `stale` is a valid failure reason from this minor on.
## v1.7 (F102, ADR 0043)
- Lockstep minor 7 on both sides (lockstep: brain and client ship together) (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 7`. A peer on any other minor is refused with `version_mismatch` / `.versionMismatch`. Minors 4–6 are claimed by F050, F053 and F058. **Renumber rule:** F102 takes the lowest minor above every merged bump; if one of those slips or another feature claims 7 first, this section, the constants, the goldens and the tests move together (one commit), with no design change.
- New type `listen` (brain→client, `agt_session`): `{"utterance_id": "utt_…", "op": "start" | "end" | "cancel"}`. The utterance id is minted by the menu-bar app and travels unchanged to the client and back on `listen_status` and `transcript`.
- New type `listen_status` (client→brain, `agt_session`): `{"utterance_id", "state", "reason"}`. `state` ∈ `listening`, `finishing`, `max_duration`, `finished`, `cancelled`, `stopped`, `timed_out`, `speech_failed`, `audio_failed`, `refused`; `reason` is a closed enum iff `refused` (`stopped`, `private_mode_invalid`, `busy`, `microphone_denied`, `microphone_not_determined`, `stt_assets_not_installed`, `stt_assets_downloading`, `stt_locale_unsupported`, `stt_device_unsupported`, `speech_failed`, `audio_failed`), else `null`. Never text.
- Semantics: exactly one terminal state per utterance id; `listening`, `finishing` and `max_duration` are not terminal (after `max_duration` the final `transcript` still follows, then `finished`). No live, arm or confirm field anywhere.
- `hello` (wording only): `capabilities` lists `on_device_stt` only once the client's cached engine probe succeeded (never awaited by the handshake); `permissions.microphone` is the real record permission.
- Fixtures: valid `listen--{start,end,cancel}`, one `listen_status--<state>` per state and one `listen_status--refused-<reason>` per reason; invalid `listen--{bad-id,unknown-op,agent-scoped,live-field}`, `listen_status--{unknown-state,refused-no-reason,finished-with-reason,free-text-reason,agent-scoped,text-field}`.

## v1.8 (F062, ADR 0048)
- Lockstep minor 8 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 8`. A peer on any other minor is refused with `version_mismatch` / `.versionMismatch`. Minor 7 is F102's. **Renumber rule** (docs/sprints/F062.md Rev 2 R1): at merge, minor = main's + 1; `brain/hc/server/hello.py`, `ProtocolVersion.swift`, the golden hellos, this heading, the Swift schema copy and the lockstep tests move together.
- `act_result` gains a required, nullable `range`: `{"location": n, "length": n}` (UTF-16 units, each 0 ≤ n ≤ 2147483647, closed object) or `null`. Non-null only with `status: "verified"` (schema `if/then` and the pydantic model; so no new schema/model difference). It is where an insert's text landed, proven by the client's byte-exact read-back plus one caret read right after the write; the brain's undo journal (F062) settles `applied` only with it. Numbers only: no text from the app crosses the wire. The client sends it only for `insert` and never past Int32.
- Fixtures: every `act_result*` carries `"range": null`; new valid `act_result--verified-range`; invalid `act_result--range-{missing,missing-length,negative,over-int32,extra-key,string,on-failed,on-unverifiable,on-refused}`.

## v1.9 (F185, ADR 0051)
- Lockstep minor 9 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 9`. A peer on any other minor is refused with `version_mismatch` / `.versionMismatch`. Minor 8 is F062's. **Renumber rule** (docs/sprints/F185.md § 1.1, F062 R1): at merge, minor = main's + 1; the constants, the golden hellos, this heading, the Swift schema copy, the ticket golden and the lockstep tests move together.
- `act` and `bring_forward` gain a required `task_seq` (integer 1 … 2^31−1), covered by the ticket MAC (the whole body minus `ticket`): the task epoch of the brain session's task (`hc run`: always 1; an app tree counts up per task). The ticket golden is regenerated with it.
- New type `task_cancel` (brain→client, agent-scoped, never `agt_session`): `{"task_seq": n}`. No ticket: it only stops and releases. The client raises that agent's task fence to `n` on receipt; every later `act` / `bring_forward` for the agent with `task_seq ≤` the fence is refused `replaced` with zero posts (checked after the MAC and arm id, before expiry and the replay record). The fence only rises, survives a re-arm, and is per agent.
- New type `task_cancelled` (client→brain, agent-scoped): `{"task_seq", "released": 0…1024, "failed": 0…1024, "hold": "restored" | "left_alone" | "none"}`, sent after any act in flight, any observe already received, the release of the agent's held input (never sealing the ledger) and the end of its hold. `failed > 0` means an up could not be posted: the client has stopped itself, and the brain stops too. A lower or equal `task_seq` is acked with zeros. Counts and closed values only.
- `refusal_reason` (and `act_result.reason`'s inline enum, `bring_forward_done.reason`) gains `replaced`; `$defs/type_name` gains the two types. Live is untouched by all of this: a replacement is a task cancel, not a stop (launch.md L18).
- Wire directions cover 27 types (post-handshake 24). Fixtures: every `act*` / `bring_forward*` carries `task_seq`; new `task_cancel`, `task_cancelled--{none,restored,left-alone,failed}`, `act_result--refused-replaced`, `bring_forward_done--refused-replaced`; invalid `task_cancel--{agt-session,seq-zero,seq-missing,extra-field}`, `task_cancelled--{released-negative,hold-unknown,failed-missing,agt-session}`, `act--task-seq-{missing,zero,string}`, `bring_forward--task-seq-missing`.

## v1.10 (F186, ADR 0052)
- Lockstep minor 10 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 10`. A peer on any other minor is refused with `version_mismatch` / `.versionMismatch`. Minor 9 is F185's, 8 F062's. **Renumber rule** (docs/sprints/F186.md D9; F185 also claims main + 1): at merge, minor = the merged main's minor + 1; `brain/hc/server/hello.py`, `ProtocolVersion.swift`, the golden hellos, this heading, the Swift schema copy and the lockstep tests (Python and Swift) move together in one commit, with no design change.
- `observation` elements gain two required, nullable keys:
  - `subrole`: the raw AX subrole when it is a valid role string (`^[A-Za-z]{1,64}$`), else `null` (missing, not a string, invalid, over the cap or unreadable). From the read the walk already makes; no new AX call. A secure row keeps its subrole (secure wins in the brain).
  - `in_web`: `true` under an `AXWebArea` (the web area itself included; inherited at any depth), `false` when every ancestor's role was verified and none is a web area, `null` when an ancestor's role couldn't be verified (not a valid role string) and the node isn't already inside a web area.
  - `window_default_button` (Rev 3): the row's root window has a default button (`kAXDefaultButtonAttribute`
    is an element: `true`), none (attribute missing: `false`), or the read failed or gave another value (`null`).
    One read per root window, inherited by every row in it. Return fires a default button before the focused
    field sees the key, so the brain treats anything but `false` as a send.
- None of the three is a fingerprint input, and none is rendered into the element table or the planner prompt. Only `hc.safety.search_return` decides on them (F186: a plain Return in a search field or a pinned browser address bar is navigation; spec S-2a). `null` always means send.
- Fixtures: every valid `observation*` element carries all three keys; new valid `observation--search-fields`; invalid `observation--subrole-{space,too-long,number,missing}`, `observation--in-web-{string,number,missing}`, `observation--window-default-button-{string,missing}`.

## v1.11 (F063, ADR 0059)
- Lockstep minor 11 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 11`. A peer on any other minor is refused with `version_mismatch` / `.versionMismatch`. Minor 10 is F186's (renumbered at merge). **Renumber rule** (docs/sprints/F062.md Rev 2 R1): at merge, minor = main's + 1, in one commit.
- `act.args` `replace_range` gains a required `expect` (string, at most 2,000 characters): the client writes only if the field's UTF-16 units at `[location, location + length)` are exactly `expect`'s; otherwise `refused/stale` with nothing written. On `failed`, `act_us` is set iff the `kAXSelectedText` write was attempted (as for `insert`). No new reason or type. Fixtures: `act--replace-range` carries `expect`; new valid `act--replace-range-empty-text`; invalid `act--replace-range-expect-{missing,too-long,number}`.

## v1.12 (F191, ADR 0061)
- Lockstep minor 12 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 12`. A peer on any other minor is refused with `version_mismatch` / `.versionMismatch`. Minor 11 is F063's. **Renumber rule** (docs/sprints/F062.md Rev 2 R1, F191 D1): at merge, minor = merged main's app/client minor + 1; the constants, the golden hellos, this heading, the Swift schema copy and the lockstep tests move together in one commit. The app channel (`protocol/app/`) is a separate version and is not touched.
- New type `apps` (brain→client, agent-scoped, never `agt_session`): `{"private_app": bundle_id | null}` (closed, the key required). The brain always sends `null` and never sends `apps` in Private mode; a request naming an app latches the client's Private mode latch exactly like `observe` and is refused. No ticket: it reads no app and posts nothing, in Rehearsal and Live alike. The brain sends it only to a client whose hello lists `apps_result`.
- New type `apps_result` (client→brain, the request's agent): `{"reply_to": msg_id, "status": "listed" | "refused", "reason": null | "private_mode", "truncated": bool, "apps": [entry, … at most 2,000]}`, entry `{"bundle_id", "name": string ≤ 128 code points | null, "pids": [pid, … ≤ 16, unique], "installed": bool}` (all keys required, closed). Schema `if/then`, mirrored by both models: `refused` ⇔ a reason, and then `apps` is `[]` and `truncated` is `false`; an entry with `installed: false` has at least one pid. `name` is unrestricted text on purpose (one hostile name must not void the catalog): the brain scrubs it and never logs it or sends it to a model. Sorted by bundle id; `truncated` when more than 2,000 existed or a scan bound was hit. No paths, icons or versions: no paths cross the wire (they carry the user name).
- `$defs/type_name` gains the two types; wire directions cover 29 types (post-handshake 26). Fixtures: valid `apps`, `apps--private-app`, `apps_result--{listed,listed-empty,truncated,refused-private-mode,name-null,two-pids,running-only}`; 26 invalid ones with expected reasons in `tests/contract/apps_expectations.py`. The worst-case answer (2,000 entries, 255-character ids, 128 escaped control-character names, 16 pids) is about 2.5 MB, under the 4 MiB frame cap.

## v1.13 (pointer-click, ADR 0071)
- Lockstep minor 13 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 13`.
- `act_result` gains a required `via`: the tap click-ladder rung that acted, `"press" | "ancestor_press" | "select" | "show_menu" | "pick" | "focus" | "pointer"`, or `null` (every other verb, nothing tried). Always `null` on `refused` (schema `allOf`, both models). Closed values only; the brain writes it to the local steps log.
- Fixtures: every `act_result*` carries `via`; new `act_result--verified-via`; invalid `act_result--via-{missing,unknown,on-refused}`.

## v1.14 (return-smart, ADR 0072)
- Lockstep minor 14 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 14`. A peer on any other minor is refused with `version_mismatch` / `.versionMismatch`. Minor 13 is pointer-click's, 12 F191's (renumbered at merge). **Renumber rule** (F191 D1): at merge, minor = merged main's client minor + 1; the constants, the golden hellos, this heading, the Swift schema copy and the lockstep tests move together in one commit.
- `observation` elements gain three required, nullable booleans (Return structure; none is a fingerprint input or rendered; only `hc.safety.search_return` decides on them, and `null` never qualifies a search):
  - `in_search`: under an ancestor whose subrole is exactly `AXLandmarkSearch` (ARIA `role=search`, `<search>`, a `<form role=search>`); inherited like `in_web`, `null` under an ancestor whose role isn't a valid role string. No new AX read.
  - `in_toolbar`: under an ancestor whose role is exactly `AXToolbar`; same inheritance. No new AX read.
  - `autocomplete`: a non-secure text row (`AXTextField`, `AXTextArea`, `AXSearchField`, `AXComboBox`) whose `AXAutocompleteValue` is exactly `list`, `both` or `inline`, or whose `AXHasPopup` is true with an `AXPopupValue` of exactly `listbox`; `false` otherwise (and for every non-text row); `null` when one of those reads failed or the row is secure. At most three budgeted reads per text row.
- Fixtures: every `observation*` element carries the three keys; new valid `observation--return-facts`; invalid `observation--{in-search,in-toolbar,autocomplete}-{missing,string}`.

## v1.15 (vision-core, ADR 0073, docs/design/vision-first.md § 13)
- Lockstep minor 15 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 15`. A peer on any other minor is refused with `version_mismatch` / `.versionMismatch`. **Renumber rule** (F191 D1): at merge, minor = merged main's client minor + 1; the constants, the golden hellos, this heading, the Swift schema copy and the lockstep tests move together in one commit.
- Six new agent-scoped types (wire directions now 35 types):
  - `screen` (B→C) `{purpose: turn | zoom | cursor, region: {x0,y0,x1,y1} | null}`: read-only, no ticket. `screen_result` (C→B) `{reply_to, status: ok | refused, reason: null | private_mode | denied_app | no_permission | failed | stopped, shot_id, width, height, image: {media_type: image/jpeg | image/png, data (base64, ≤ 3.5 MB)} | null, cursor: {x,y} | null, context: {app, bundle_id, pid, window_title, url, focused: {role, label, secure} | null, controls[≤ 25]} | null}`; `refused` ⇔ a reason, then no shot and no image (schema `if/then`, both models).
  - `hit_test` (B→C) `{shot_id, point: {x,y} | null}` (null: the focused element). `hit_result` (C→B) `{reply_to, status: ok | none | refused, reason, facts: {role, subrole, label ≤ 80, secure, in_web, bundle_id, pid, fingerprint} | null, screen: point | null}`.
  - `input` (B→C, **ticketed**: MAC kind `input` over the body without `ticket`, like `act`) `{action_id, decision_id, ticket, arm_id, expires_ns, task_seq, shot_id, member, args: {point, to, text ≤ 4,000, direction, amount 1–15, repeat 1–20, duration_ms ≤ 10,000, mods}, app: {bundle_id, pid}, fingerprint | null}`; `member` is one of the 13 posting toolset members or `launch`. `input_result` (C→B) `{action_id, status: done | failed | refused, reason (closed), ms}`; `done` ⇔ no reason.
- Shot coordinates are integers 0–4095 in the shot's pixel space; the client maps them with the shot it made and refuses a point outside it (`out_of_range`), never clamps. Screen text in `screen_result` / `hit_result` is untrusted.
- Fixtures: valid `screen*`, `screen_result--{ok,png-no-context,refused-private-mode}`, `hit_test*`, `hit_result--{ok,none,refused-out-of-range}`, `input--*` (every member), `input_result--{done,refused-stale,failed}`; 13 invalid ones with expected reasons in `tests/contract/cu_expectations.py`.

## v1.16 (vision-p2, ADR 0076)
- Lockstep minor 16 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 16`. A peer on any other minor is refused with `version_mismatch` / `.versionMismatch`. **Renumber rule** (F191 D1): at merge, minor = merged main's client minor + 1; the constants, the golden hellos, this heading, the Swift schema copy and the lockstep tests move together in one commit.
- `input.member` gains the direct routes `paste` (`args.text`: the text, pasted with the user's pasteboard saved and put back), `open_url` (`args.text`: an `http`/`https` URL; `app.bundle_id`: the browser the gate resolved; the client opens it with exactly that app and only if the app handles the URL), `spotlight` (`args.text`: the query; ⌘Space at the HID tap, then the query pasted into Spotlight) and `space_left` / `space_right` (⌃← / ⌃→ at the HID tap; no args).
- `hit_result.facts` gains five required, nullable facts from the same ancestor walk as `in_web` (ADR 0072's Return structure, so a Return in a search box just runs on the vision path): `container` (`none | sheet | dialog | popover`), `in_search`, `in_toolbar`, `autocomplete`, `default_button` (the element's window has a default button). `null` is unknown and never qualifies a search.
- `screen_result.reason`, `hit_result.reason` and `input_result.reason` gain `private_window`: a private browsing window (Safari Private, Chrome Incognito, Firefox Private, Edge InPrivate) is in front, so nothing is captured, read or posted (docs/policy.md: private windows are never captured).
- No new type. `user_activity` (client→brain, unchanged body) is now sent by the client while Live, at most every 250 ms, when the stop tap sees input that isn't ours (no event-source marker, not our pid): the brain's computer-use loop pauses at once and resumes from a fresh screenshot after 1.5 s without it.
- Fixtures: valid `input--{paste,open-url,spotlight,space-left,space-right}`, `hit_result--{search-facts,facts-unknown}`, `screen_result--refused-private-window`, `input_result--refused-private-window`; `hit_result--ok` carries the new facts; invalid `hit_result--{in-search-missing,container-unknown}`.

## v1.17 (sys-controls, ADR 0078)
- Lockstep minor 17 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 17`. Renumber rule as in v1.16: at merge, minor = merged main's client minor + 1 (another branch may take 17 first).
- `input.member` gains `media` (`args.text`: one of `play_pause | next | previous | volume_up | volume_down | mute`; `app`: the front app the gate judged the key against, with its pid; the client posts the system media / volume key, an `NX_SUBTYPE_AUX_CONTROL_BUTTONS` system-defined event, at the HID tap, only while that app is in front) and `window` (`args.text`: one of `full_screen | exit_full_screen | minimize | minimize_all | tile_left | tile_right | other_display`; `app.bundle_id`: the app hard-deny resolved, `pid` null; the client arranges that running app's focused window through Accessibility, or for `minimize_all` hides every regular app but its own and the excluded ones). The closed value sets are enforced by the brain's body check and the client, not the schema (`args.text` stays a bounded string).
- `input_result.reason` gains `not_running`: the app a `window` step names has no running regular instance.
- Fixtures: valid `input--{media,window}`, `input_result--refused-not-running`.
## v1.18 (file-tools, ADR 0079)
- Lockstep minor 18 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 18`. A peer on any other minor is refused with `version_mismatch` / `.versionMismatch`. Minor 17 is the media/window tools branch's; **renumber rule** (F191 D1): at merge, minor = merged main's client minor + 1; the constants, the golden hellos, this heading, the Swift schema copy and the lockstep tests move together in one commit.
- `input.member` gains `files` (app `com.apple.finder`, `pid: null`; every other arg null). `input.args` gains a required, nullable `files`: `{op: stat | list | reveal | open | new_folder | move | rename | zip | trash | screenshot, paths: [1–100 paths ≤ 1,024 chars, no control characters], dest: path | null (move), name: ≤ 255 chars, no `/` or `:` | null (rename), window: front | screen | null (screenshot), judged: {count 0–100, overwrite, runnable} | null}`. `judged` is the read-only `stat` step's facts the gate decided on (null only for `stat`); the client re-reads them at post time and refuses `stale` when they changed (trash: the count; move / rename: whether the destination exists; open: whether the item is runnable). The ticket's MAC covers the whole body as before.
- `input_result` gains a required, nullable `files`: `{facts: {count, folder ≤ 80 | null, overwrite, runnable} | null (stat), items: [≤ 200 {name ≤ 255, kind: folder | file | app | alias | other, bytes | null, modified | null, added | null}] | null (list, newest first; dates are local `YYYY-MM-DDTHH:MM`), more: count | null, undo: [≤ 100 {src | null, dst | null}] | null}` (`src: null`: created; a trash's `dst` is the item's place in the Trash). Item and file names are untrusted data: the brain fences them before any prompt and never logs them.
- `input_result.reason` gains `off_limits` (a path outside the home folder, under ~/Library, hidden, handcuffs' own app or data, or a symlink resolving out of bounds), `not_found` and `exists`.
- Fixtures: valid `input--files-{trash,stat,rename,screenshot}`, `input_result--files-{list,stat,trash}`, `input_result--refused-off-limits`; every `input*` / `input_result*` fixture carries `files: null`; invalid `input--files-{unknown-op,no-paths,name-slash}`, `input_result--files-unknown-kind`.
## v1.19 (v0.2 assistant site; minor bumped at the v0.2 integration merge)
- Lockstep minor 19 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 19`. Minor 19 includes the v1.17 (media / window) and v1.18 (files) bodies merged at the v0.2 integration.
- `hit_facts.site` (required, nullable): the host of the web page holding the element (lowercase
  `[a-z0-9.-]{1,253}`), read by the client at hit time from the nearest AXWebArea's AXURL; null outside web
  content or unread. The gate's assistant-site rule (hc.safety.assistants) reads it.
- Security pass 2026-12-24 (same minor, before merge): `files.facts` and `files.judged` gain a required `items` (≤ 100 `{path, name ≤ 255, kind: folder | file | app | alias | link | other, inside: 0–10,000 | null, id: "dev:inode"}`): each item as the client resolved it (a symbolic link's own place for trash / move / rename, an alias's target for open), how many items a folder holds (nested, capped), and its identity. The brain binds them into `judged`; the client recomputes them right before the effect and refuses `stale` on any difference. `judged.items` is `[]` for operations without a stat step.
## v1.20 (click-identity, ADR 0082)
- Lockstep minor 20 on both sides (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 20`. Renumber rule as in v1.16: at merge, minor = merged main's client minor + 1.
- `input_result` gains a required, nullable boolean `changed`: after a `done` pointer or key step (clicks, drag, scroll, `key`, `hold_key`), whether the front window's accessibility snapshot (front app, focused element, window title, and the count and digest of its first ~200 elements' role, label, frame and character count, never a value) differed from the one read just before the post, within a 1.5 s settle. `null`: not measured (typing, pasting, a move, app-level members, a refusal or failure) or unreadable. The brain never ends a task with "done" right after a step that changed nothing.
- Fixtures: every `input_result*` fixture carries `changed` (null); new valid `input_result--done-{changed,unchanged}`; invalid `input_result--changed-{missing,string}`.

## v1.21 (voice barge-in, ADR 0083)
- Lockstep minor 21 (the integration merge after v1.20).
- `listen_status.echo` (required, nullable): `"cancelled" | "raw" | null`. The client sets it on `listening`:
  `cancelled` when Apple voice processing runs on its input node (the Mac's own output is taken out of the
  mic), `raw` for the plain microphone; null on every other state. A second `listening` for the same utterance
  says the mode changed (voice processing gave 2 s of digital silence and the raw mic took over). Never text.
  The brain passes it to the app as `mic.echo` (app channel 1.14).
- Fixtures: valid `listen_status--listening-echo-{cancelled,raw}`; invalid `listen_status--echo-{unknown,missing}`;
  every `listen_status` fixture carries `echo`.

## v1.22 (integrations, ADR 0085)
- Lockstep minor 22. `input.member` gains `integration` (calendar, reminders and contacts through the Mac's own
  stores; no window opens). `input.args.integration` (required, null on every other member):
  `{capability: calendar | reminders | contacts, op: stat | list | create | move | delete | complete | resolve,
  purpose: move | delete | null (a stat's), span: today | tomorrow | this_week | overdue | all | range | null,
  start, end, due: local minute "YYYY-MM-DDTHH:MM" | null, id: opaque printable ASCII ≤ 300 | null, title,
  collection, location, name: one line ≤ 200 | null, notes: ≤ 2000 | null, judged: {has_attendees, start, end} |
  null}`. The wire app is `integration.<capability>` with no pid.
- `input_result.integration` (required, null otherwise): `{events ≤ 50, reminders ≤ 100, contacts ≤ 5, more, item
  (a stat's event, a create / move's result), undo {op: created | moved | deleted | completed, id, start, end,
  event}}`. An event: id, title, start, end, all_day, location, calendar, has_attendees, join_link (https only).
  A contact: name, ≤ 5 emails, ≤ 5 phones.
- `input_result.reason` gains `no_access` (the macOS permission for that store isn't granted).
- Fixtures: valid `input--integration-{list,move,reminder,contacts}`,
  `input_result--integration-{events,stat,delete,contacts,reminders}`, `input_result--refused-no-access`; invalid
  `input--integration-{unknown-op,bad-minute,title-newline}`, `input_result--integration-http-link`; every
  `input` / `input_result` fixture carries `integration: null`.

## v1.23 (cloud speech, ADR 0088)
- Lockstep minor 23 (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 23`.
- `listen.stream` (required boolean): on `start`, the brain asks the client to stream this utterance's audio for
  cloud speech (a streaming `[stt]` route in `cloud` mode, not Private mode); false on `end` / `cancel` and
  whenever speech stays on this Mac. The client still transcribes on device in parallel (captions, fallback).
- New client → brain types (session agent), sent only for a `stream: true` utterance and only after the client's
  on-device voice detection heard speech:
  - `audio_begin{utterance_id, keyterms}`: up to 50 keyterms of 1–40 characters, no control characters (app names;
    first names only when Contacts is granted). Untrusted user data, never logged.
  - `audio_frame{utterance_id, seq 0–100000, pcm}`: base64 of at most 80 ms of 16 kHz mono PCM16 (2560 bytes,
    3416 characters); the first frames carry ~300 ms of pre-roll. Never logged or stored.
  - `audio_end{utterance_id, dropped}`: the utterance's audio ended; `dropped` counts frames the client's bounded
    queue dropped (oldest first) so audio never starves the heartbeat.
- Fixtures: valid `listen--start-stream`, `audio_begin{,--no-keyterms}`, `audio_frame{,--short}`,
  `audio_end{,--dropped}`; invalid `listen--stream-{string,missing}`, `audio_begin--{too-many-keyterms,
  keyterm-newline,agent-scoped}`, `audio_frame--{too-long,not-base64,negative-seq,text-field}`,
  `audio_end--dropped-missing`; every `listen` fixture carries `stream`.

## v1.24 (stale sub-cause)
- Lockstep minor 24 (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 24`.
- `input_result.stale_why` (required, null otherwise): why the client's pre-post check refused a step as `stale`,
  closed values only: `front_changed`, `app_at_point`, `fingerprint_unjudged`, `judged_gone_no_twin`,
  `twin_ambiguous`, `facts_changed`, `site_changed`, `not_under`, `moved`, `focus_changed`. The brain writes it to
  the steps log's `cu_step` record (never screen text).
- Fixtures: valid `input_result--refused-stale-why`; invalid `input_result--stale-why-unknown`; every
  `input_result` fixture carries `stale_why`.

## v1.25 (live map, docs/engine/plan.md § 10)
- Lockstep minor 25 (`PROTOCOL_MINOR`, Swift `ProtocolVersion.minor`); golden `hello` / `hello_ok` carry `minor: 25`.
- New agent-scoped types `map` (B→C) `{text: 1–120 chars | null (pass B: named search), boxes (pass C: plain
  clickable boxes)}` and `map_result` (C→B) `{reply_to, status: ok | not_ready | no_web_content | refused, reason
  (iff refused), map_version, fingerprint "mfp_…", app, site (host), title ≤ 200, stale, truncated, ms, elements
  [≤ 300 {id 1–65535, role, label ≤ 120 | null, inferred, x, y, w, h (global points), enabled, focused, selected,
  press, sensitive, window}]}`. Read-only, no ticket. No element carries a value. Ids are stable within a version.
- `input.member` gains `map_act`; `input.args.map` (required, null otherwise) `{map_version, element_id, kind:
  click | focus | type | key, expected: page | menu | control | text | search | scroll | any, judged: {role, label,
  sensitive}}` (the facts the gate judged; the client acts only on an element that still has them). `args.text`
  carries the text for `type` and the combo for `key`. `point` is null.
- `input_result.map` (required, null otherwise) `{outcome: confirmed | no_effect | uncertain | blocked,
  effect_seen, route_used: click | click_point2 | keys | type, timings {find_ms, check_ms, act_ms, verify_ms}}`;
  `input_result.reason` gains `covered` (another control answers at the point) and `disabled`.
- Fixtures: valid `map{,--named}`, `map_result--{ok,not-ready,refused-private-window}`,
  `input--map-{click,type,key,focus}`, `input_result--map-{confirmed,no-effect,uncertain,blocked-covered}`;
  invalid `map--session-agent`, `map_result--{refused-no-reason,element-value}`,
  `input--map-{unknown-kind,element-zero}`, `input_result--map-{unknown-outcome,missing}`; every `input` /
  `input_result` fixture carries `map: null`.
- Security review (same minor, before merge): `map_element.near` (required, nullable, ≤ 120): the nearest named
  ancestor's label (the AX / vision path's `near`, so the money and send rules read a price beside a final
  button); element labels, `near` and `judged.label` reject control characters (no fake lines inside a fence),
  and `title` too; also C1 controls, bidi controls (U+202A-202E, U+2066-2069) and zero-width characters
  (U+200B-200F, U+FEFF), line and paragraph separators, U+061C, U+180E and U+2060-2064. `judged` gains `near` and `inferred` (the client re-checks both before posting).
  Fixtures: valid `map_result--near`; invalid `map_result--label-newline`, `map_result--label-bidi`,
  `input--map-judged-near-missing`.

## v1.26 (live map lists, docs/engine/plan.md § 10.3)
- Lockstep minor 26; golden `hello` / `hello_ok` carry `minor: 26`.
- `map` gains a required `lists` (bool): also read the ancestry and the visible texts.
- `map_element` gains a required `group` (1–65535 | null): its nearest ancestor in `groups` (null without `lists`).
- `map_result` gains required `groups` [≤ 1000 `{id 1–65535, parent | null, role, subrole "AX…" | null, x, y, w,
  h}`] (ancestors up to 8 levels below the web area, no label, no value) and `texts` [≤ 300 `{group | null, label
  1–120, x, y, w, h}`] (visible static texts: untrusted page text, never a secure field). Both `[]` without `lists`.
- Fixtures: valid `map--lists`, `map_result--lists`; invalid `map_result--{group-bad-subrole,text-group-zero}`;
  every `map` fixture carries `lists`, every `map_result` `groups` / `texts`, every element `group`.

## v1.27 (map beyond and view, release 1 check)
- Lockstep minor 27; golden `hello` / `hello_ok` / `hello--test-harness` carry `minor: 27`.
- `map` gains a required `beyond` (bool): with `text`, pass B also finds controls (pass A's kinds, never a field)
  whose text contains it outside the visible part (≤ 40), so an exact name below the fold beats a visible
  "contains" and the brain scrolls to it before pressing.
- `map_result` gains a required `view` (`{x, y, w, h}` | null; null unless `ok`): the web area's frame clipped to
  its window, in global points. Elements outside it need a scroll first; the client's checks refuse a press
  there anyway.
- Fixtures: valid `map--beyond`; invalid `map_result--view-negative`; every `map` fixture carries `beyond`, every
  `map_result` `view`.

## v1.28 (forms: choose and set, docs/engine/plan.md § 5 R2.3)
- Lockstep minor 28; golden `hello` / `hello_ok` / `hello--test-harness` carry `minor: 28`.
- `map_act_args.kind` gains `choose` (args `text`: the value; a dropdown, listbox, suggestion field or date
  field is set to the option or date named by it, opened, chosen and verified on the client; a date is ISO
  `yyyy-mm-dd`) and `set` (args `text`: `on` | `off`; a checkbox, radio or switch is pressed only when its
  state differs, then verified). The gate judges `choose` as a pick of that item, `set` as a press.
- Fixtures: valid `input--map-choose`, `input--map-set`.

## v1.29 (native map: Mac apps, menus, AX press; docs/engine/plan.md § 5 R3.1)
- Lockstep minor 29; golden `hello` / `hello_ok` / `hello--test-harness` carry `minor: 29`.
- `map.menus` (required bool): also list the app's menu bar commands (the system's own first menu never).
- `map_element.keys` (string `^[a-z0-9]+(\+[a-z0-9]+)*$`, ≤ 40, or null): a menu command's keyboard shortcut in
  the key grammar (`cmd+shift+n`); `map_element.menu` (required bool): an item of the app's menu bar, pressed
  through accessibility, whose frame is empty while its menu is closed.
- `map_outcome.route_used` gains `press`: a native control (outside any web area) pressed with AXPress.
- A window without a page-sized web area (not a Chromium browser or an Electron app) answers `ok` with its
  native controls instead of `no_web_content`.
- Fixtures: valid `map--menus`, `map_result--native`, `input_result--map-press`; invalid `map--menus-missing`,
  `map_result--keys-upper`, `map_result--keys-empty-part`, `map_result--menu-missing`; every `map` fixture
  carries `menus`, every map element `keys` and `menu`.

## v1.30 (Release 3: vision, sliders, hover menus, frames, drag and drop; docs/engine/plan.md § 5 R3.2-3)
- Lockstep minor 30; golden `hello` / `hello_ok` / `hello--test-harness` carry `minor: 30`.
- `map` gains `plain` (pass B also keeps named elements that list no AXPress: a hover menu's trigger, a drag's
  source or drop target; they come back with `press: false`) and `also` (a second named search, a drag's drop
  target).
- `map_element` gains `in_frame` (inside an embedded frame's own web area, same-origin or cross-origin; its
  text is page text like any other).
- `map_act_args.kind` gains `slide` (args `text`: the value, "30%", "200", "min", "max"; real keys on the
  focused slider, else a drag of its thumb, then the value is verified), `hover` (the pointer rests on the
  element; no button) and `drag` (press, moves in steps, release on `drop`); `map_act_args.drop` (nullable:
  `drag` only) names the drop target `{element_id, judged}` in the same map version; the client refuses a drag
  without one. `map_outcome.route_used` gains `drag`. The gate judges `slide` as a press, `hover` as a pointer
  move, `drag` as a drag on where it lands.
- `screen_result` gains `display` (nullable: turn shots): the captured display's size in global points, so
  the brain maps map frames onto shot pixels (the vision route's crop).
- Fixtures: valid `input--map-slide`, `input--map-hover`, `input--map-drag`, `map--plain`,
  `map_result--frame`; every `map` carries `plain` / `also`, every map element `in_frame`, every `map_act`
  `drop`, every `screen_result` `display`.

## v1.31 (pre-launch seam review M(c): map element subrole)
- Lockstep minor 31; golden `hello` / `hello_ok` / `hello--test-harness` carry `minor: 31`.
- `map_element` gains `subrole` (nullable; the raw AX subrole when it is "AX" + 1-60 letters, the same pattern
  as `map_group.subrole`). The brain carries it into the gate's `TargetInfo`, so an aria-pressed button or a
  native toggle button (AXCheckBox / AXToggle) is judged as a button: never an entry control, never a consent
  box.
- Fixtures: every map element carries `subrole` (null), `map_result--native` has an AXToggle.

## v1.32 (editing: append; 2026-12-26 launch test, appending failed 5/5)
- Lockstep minor 32; golden `hello` / `hello_ok` / `hello--test-harness` carry `minor: 32`.
- `map_act_args.kind` gains `append` (args `text`: typed after what a text field, text area or editor already
  holds; the client focuses it, moves the caret to the end with cmd+Down and confirms it there, never selects
  or replaces anything, types, then reads back that the character count grew by the text and the caret is at
  the new end, and that a value short enough to read ends with the text: `confirmed` + `text`). One leading
  `\n` starts a new line (shift+Return; an `AXTextArea` only, else `unsupported`). The gate judges it as
  typing (`put` at `end`; the member `map.append` is a typing step in the policy table), a line break like
  any typed line break.
- Fixtures: valid `input--map-append`.

## v1.33 (fix-actions, 2026-12-26)
- `files_args.op` gains `put_back`: `paths` is one item directly inside the user's own Trash (a path a
  `trash` step's undo record reported), `dest` the full path it goes back to. The client refuses anything else
  (`off_limits`: not directly in `~/.Trash`; `exists`: something is at `dest`; `not_found`), moves it there
  and reports the undo record. `judged` is `{count: 1, items: [the trashed item]}` (no stat step: the brain
  only puts back what it recorded); the client refuses `stale` unless the item in the Trash has that
  item's dev:inode. It is the brain's "undo that" for a trash (hc.cu.files_undo), gated like any file
  change (`file_change`).
- Lockstep minor 33. Fixtures: valid `input--files-put-back`; `hello` / `hello_ok` / `hello--test-harness` carry
  `minor: 33`.
