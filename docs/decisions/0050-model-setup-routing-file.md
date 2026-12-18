# 0050 — Model setup: the app writes routing.toml and injects only the routed provider's key

**Status:** proposed (F154, 2026-12-18). Contract: docs/sprints/F154.md (Rev 2.1).

**Context.** F154 stands in for F113 (launch.md L10). The app needs a way to pick the planner's provider and
model, store the API key in the Keychain (F107, ADR 0042) and write `routing.toml`, which the brain reads with
its strict loader (F088). The F107 security review required three follow-ups:
- R-A: inject only the routed provider's key;
- R-B: wire `KeyStore.resetDenials` as "try again";
- R-C: grey out Stop while a key load is pending.

## Decision

**What can be chosen.** Only the planner: a provider from a pinned catalog, a model, and an optional address.
- Decisions stay offline heuristics: no `[decisions]` table is written.
- Speech stays on this Mac: `[stt] provider = "on_device"` is written.
- Cloud providers (labelled "API key") take only pinned model ids. Local providers (ollama, lmstudio, vllm,
  labelled "Runs locally") take a typed model name, checked with the brain's model rule, and never a key.
- No `key_env`, `send_key_locally` or mode field is ever written.
- The catalog holds no numbers. Every row says "Speed: not measured · Success rate: not measured".

**Pinned model ids (checked 2026-12-18):**
- anthropic: `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`
  (https://platform.claude.com/docs/en/about-claude/models/overview).
- openai: `gpt-6.3-astra`, `gpt-6.2-sol`, `gpt-6-luna` (https://developers.openai.com/api/docs/models).
- gemini: `gemini-4-carbon`, `gemini-4-neon`, `gemini-4-hydrogen` (https://aistudio.google.com/docs/models).
- openrouter: `anthropic/claude-opus-5.5` (https://openrouter.ai/anthropic/claude-opus-5-5).

**Addresses and labels.**
- Normalisation matches httpx: scheme and host are lowercased, and the default port (`:443` / `:80`) is dropped.
- An IDN host is converted to punycode with Foundation `URLComponents.encodedHost` (macOS 13+;
  https://developer.apple.com/documentation/foundation/urlcomponents/encodedhost). The conversion was checked on
  this machine: `bücher.example` → `xn--bcher-kva.example`, and a Cyrillic look-alike → `xn--pple-43d.com`.
  Both match httpx's `raw_host`.
- The app refuses more than the brain does:
  - `%`, a trailing dot in the host, quotes and spaces;
  - any IPv6 address except `[::1]`;
  - a port with a leading zero or out of range;
  - over 300 characters.
- A typed address equal to the provider's default URL writes nothing.
- A host other than the provider's usual one writes `allow_custom_host = true` and is labelled
  "custom host: <ascii host>". This follows the brain's `_usual_host`, and includes a localhost proxy for a cloud
  provider. A local provider on a local host is labelled "runs on this Mac (<host>)".

**Writing the file.** `RoutingWriter` mirrors `hc.core.owned_file.write_atomic`.
- The folder is created 0700 if missing, then checked through its own descriptor. It must be owned by us, not
  group- or world-writable, and have no ACL (`acl_get_fd_np`; "can't tell" is refused).
- Only one writer at a time: writes never run on main, and `flock(LOCK_EX|LOCK_NB)` is held on the folder.
- The new file is written as an `O_EXCL|O_NOFOLLOW` temp file, set to `fchmod 0600`, written in full and fsynced,
  then moved into place with `renameat`. The folder is fsynced last.
- An existing file that isn't the app's last rendering needs the user's confirmation before it is replaced.
- Symlinks, FIFOs and directories at the file's path are refused. So are files someone else could write, and files
  over 64 KiB. Each refusal has its own message.
- The saved choice is stored right after the rename, so the routed key always matches the file on disk.

**R-A: which key a spawn gets.** This is decided at every key load, on the key source's queue:
1. If a choice was saved in the app: that choice's cloud provider. A local provider gets nothing.
2. Only if nothing was saved: the `[planner] provider` of `routing.toml`.
   - The file is read through the same descriptor checks as the writer (`RoutingPeek`).
   - It is then scanned by `RoutingScan`, a whole-file line grammar that is a strict subset of TOML.
   - The scanner allows bare headers and keys; basic strings without escapes; literal strings; booleans; plain
     decimals (no leading zeros); and comments without control characters other than tab. Duplicates fail.
   - A `key_env` in `[planner]` means no key, because the app only ever injects the default name.
   - So an accepted file means what it says to `tomllib`, which a corpus of 75 files pins, 43 of them adversarial.
3. Otherwise: no key.

The derived provider is never persisted. Existing hand-written setups (batch B) keep working with no Save.

This scanner is not the "second parser" that ADR 0042 rejected:
- it reads one field;
- it fails closed on anything outside a small TOML subset;
- it can only narrow F107's injection, never widen it;
- the brain's own loader still decides the route.

**R-B.** "Try the keychain again" appears in the menu when the last load was denied, and as a "Try again" button
in the panel. It calls `KeyStore.resetDenials()` off-main, then `SessionHost.reload()`:
- a running tree or a pending load is stopped, and the next tree gets a fresh load;
- in `.failed`, it calls `retry()`, which clears the crash guard;
- otherwise it starts a tree now.

**R-C (coordinator decision D1).** Stop is never greyed out; F101 I1/M22 stand. R-C is met by F107 L4 (a Stop
during a pending load drops that load's keys unspawned) plus the menu line "Waiting for the keychain…" while the
load is pending.

**Presence without a prompt (item 6).**
- `KeyStore.stored()` uses only the attributes-only count query (`kSecReturnAttributes` + `kSecMatchLimitAll`).
  It never asks for data.
- The build-day check of the SDK header (`Security.framework/Headers/SecItem.h`, CLT macOS SDK) found no
  non-deprecated SecItem option that forbids UI on a **file-based** keychain query:
  - `kSecUseAuthenticationUIFail` is `API_DEPRECATED(... macos(10.11, 11.0))`, with the note "use
    kSecUseAuthenticationContext and set LAContext.interactionNotAllowed".
  - The header says of that mechanism: "on macOS, this attribute only applies to items stored in the Data
    Protection keychain. Legacy keychain items will still activate UI if needed."
  - We use the file-based (legacy) keychain (ADR 0042).
- So nothing extra is set. The claim stays "no secret is requested, so no prompt is expected", and batch B S-B10
  verifies it.
- `stored()` waits behind a read already in progress, and the panel shows "Checking…" until it answers.
  An `ambiguous` result does not count as a stored key.

**Save is refused** while a task runs or in Live. After a save, the host reloads and the new tree starts in
Rehearsal: no spec, file or setting carries a mode.

## Consequences

- Test connection is split out (proposed in progress.md). F154 has no brain change and no new process.
  `withEnvp` still has one caller.
- The app's settings allowlist is `Hotkey.defaultsKey` plus `setup.v1`.
- What the app touches on disk: `~/Library/Application Support/handcuffs/routing.toml` and the folder's lock.
  Nothing else.

## Residual risks

1. A same-uid process can edit `routing.toml` or the app's defaults. At worst, the one routed provider's key goes
   to a host that the brain's F088 rules allow. That is no wider than F107's every-key injection.
2. Swift `String`s that hold the typed key can't be wiped. The field is cleared after a successful save, and is
   kept after a failed one so the user can retry (ADR 0042 residual risk 3).
3. `flock` on the folder excludes other app instances. It does not exclude a person editing the file at the same
   moment. That edit is either replaced after the confirmation, or lands after our rename.

## Security review follow-ups (F154 review CLEAR, LOWs L1–L5)

- **L1:** a save never stops a task that started while it was in flight. The reload waits until the host is idle.
- **L2:** the saved choice decides the injected key only while routing.toml is byte-for-byte its rendering.
  Otherwise the strict scanner decides, and a missing or unsafe file means no key. This keeps a stale saved
  choice from outliving a hand-edit or a delete.
- **L3:** a routing file with `allow_custom_host = true` in any table is shown as "custom host" in the menu.
- **L4:** a cancelled replace after the key was stored says "Key saved; routing file unchanged."
- **L5 (open until batch B S-B11):** secure event input for the key field.
  - `NSSecureTextField` turns on secure event input while it is first responder. The panel is non-activating, so
    whether macOS honours that while another app is active is not documented. Batch B checks
    `IsSecureEventInputEnabled()` (and `ioreg … SecureInput`) with the key field focused.
  - If secure input is off, the fallback is to activate the app only while the key field has focus, and give
    focus back when it ends. That needs a documented exception to G-T5. **Result: _pending batch B_.**
- **An invalid `setup.v1` (evaluator L-e).** A stored value that doesn't split into three fields, or no longer
  validates (an unknown provider, a model that's no longer pinned, an address that's now refused), reads as
  "nothing saved". Resolution then falls back to the strict scan of routing.toml, exactly as if no choice had been
  saved, so a corrupt or tampered setting can never widen what is injected.
- **The postponed reload (evaluator L-f)** is dispatched asynchronously on the model's queue, never run inside the
  host's own snapshot callback. If a task starts again before it runs, it waits for the next idle.
