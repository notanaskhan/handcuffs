# 0012 — Agent profile file

**Status:** accepted (F108, 2026-12-17)

**Context.** Plan 4.6 defines the agent profile, and Phase 1 had only its core fields, hard-coded in the
session (`agt_cli`, Reads and Types on, Sends and Spends off). F108 adds a file format, validation and
storage. The profile is security-relevant: it carries permission labels, allowed apps and model choices,
and its free text sits next to the planner prompt (specialty) or near it (personality). The contract is
docs/sprints/F108.md (Rev 1 and Rev 2).

**Decision.**
- **Format: JSON, one file per agent.** The path is `~/Library/Application Support/handcuffs/agents/<id>.json`.
  - Stdlib `json` both reads and writes (https://docs.python.org/3.14/library/json.html). `tomllib` only
    reads, and an atomic writer would otherwise need a new dependency.
  - The file is canonical (sorted keys, 2-space indent, UTF-8, trailing newline), so a save of a load is
    byte-stable.
  - Duplicate keys, NaN and Infinity are refused.
- **Versioned schema.**
  - `schema: 1` is the Phase 1 core subset (`id, name, allowed_apps, labels, specialty_prompt`).
  - `schema: 2` is the full 4.6 set.
  - The loader migrates 1 → 2 in memory (`agents.migrate.MIGRATIONS`) and never rewrites a file; `save`
    writes 2.
  - A higher version is refused ("made by a newer version"), never guessed.
  - The built-in `CLI_PROFILE` is the v2 migration of the Phase 1 constants, and `session.CLI_RUN_PROFILE`
    is derived from it, with the same value as before.
- **Strict validation.**
  - Unknown keys are refused at every level, and types are exact.
  - Field limits:
    - name: 1–32 chars, NFC, one line;
    - personality and specialty: ≤ 1,000 chars;
    - notes: ≤ 4,000 chars;
    - allowed apps: ≤ 32 bundle ids, none under `dev.handcuffs`;
    - **avatar ≤ 24 chars** (Rev 1 said 32; see "Over-matching").
  - Character rules: no control, format (bidi, zero-width), private-use, unassigned or separator
    characters. ZWJ is allowed for emoji, and `\n`/`\t` in multi-line fields.
  - Errors are fixed strings naming a known field path; values and unknown names are never echoed.
- **Label defaults (proposal, F108 notes):** Reads on, Types on, Sends off, Spends off when a profile omits
  them. `safety.Labels` keeps its all-off default for "no profile".
- **Labels never remove confirmations.** A profile with every label on still gets `confirm_must` for send,
  spend, delete and credential actions (tested). Labels only deny.
  - **Requirement for F109/F123:** wiring disk profiles into runs must show the profile's labels. It must
    also require explicit user confirmation before a file-sourced profile with Sends or Spends on is used.
    Today `hc run` uses only the built-in profile, so no file can loosen a run.
- **No secrets.**
  - No field holds a key. Model refs name a provider, a model and at most one key **name**:
    - `key_env` must be `HC_<PROVIDER>_*`, the routing rule;
    - `key_keychain` names an item that F107 looks up.
  - There is no host field, so a profile can't send prompts or keys somewhere new.
  - Every string goes through `core.redact.has_secret`. It uses the same folded pattern set as `scrub`,
    and checks the values of key-shaped `HC_<PROVIDER>_*` env variables (read once per profile).
    Non-secret variables such as `HC_PRIVATE_APP` never fail a profile.
  - `save` validates before anything is written.
- **Personality.** It is read only in `hc.agents`. `planner_view(profile)` carries only the specialty prompt.
  `tests/guardrails/test_persona_free.py` fails on any `personality` attribute, keyword, name, argument or
  string constant elsewhere in `brain/hc`.
- **Storage safety** (`core.owned_file`, shared with the routing file, which keeps its own wording):
  - Reads:
    - the folder is ours, not group- or world-writable, and has no ACL;
    - the file is regular, ours, ≤ 64 KiB, and opened `O_NOFOLLOW | O_NONBLOCK` via `dir_fd`.
  - Writes:
    1. a 0600 `O_EXCL` temp file is written and fsynced;
    2. an existing destination that isn't a regular file we own is refused;
    3. `renameat`, then a folder fsync.
  - New folders are created 0700.
  - A folder fsync failure after the rename raises "saved but not confirmed on disk" and keeps the new file.
  - `load_all` fails as a whole on any bad file, more than 16 profiles, or ids that differ only by case.
  - `core/fs_acl.py` moved from `providers/`, unchanged, so `agents` (core-only) can use it.

**Over-matching (accepted false positives).** The secret check is deliberately strict:
- Prose shaped like `key: value` / `password: …` / `token=…` is refused, e.g. "Your key: be kind".
- Any run of 32+ `[A-Za-z0-9_-]` is refused. That is why avatars stop at 24 characters. A 32-character voice
  id without dots would be refused too.
- **Model ids are exempt from the 32+ run rule only.** A long hyphenated id such as
  `llama-3-1-instruct-turbo-preview-2025` (37 chars, no dot) would otherwise be refused (tested).
  - The model rule's own check (no 32+ alphanumeric run, no `sk-`/`AIza`/`xox?-`/`ghp_`) still applies.
  - So do the vendor shapes and the env values.

**Security review follow-ups (2026-12-17).**
- **The id is secret-checked.** The tail after `agt_` goes through the same check as every other string,
  so a key-shaped tail or an env value in an id is refused. Minted ids (24 hex characters) pass.
- **`personality` and `notes` are `repr=False`.** Guardrail `tests/guardrails/test_profile_whole.py` bans
  converting a whole Profile under prompts/, safety/ and session/: `to_dict`, `to_json`, `asdict`, and
  f-string, str, repr or format of a profile. Only `planner_view` may be imported there, plus `Profile` and
  `CLI_PROFILE` in session.
- **`has_secret` folds with NFKD and drops combining marks (Mn) and format characters**, so `śk-…`
  can't split a key. `scrub` is unchanged and keeps accents.
- **Env values are also looked for across fields.** The check runs on the concatenation of all fields in
  scan order and reports "agent profile: looks like a secret".
  - **Known limit:** a value split across non-adjacent fields is not caught, and neither is a vendor key
    shape split across fields.
- **Env values are compared after folding** (re-check): NFKD, with combining marks and format characters
  dropped, on both sides (`redact.contains_key`). A value set in NFC is caught when written in NFD, and the
  reverse, in a single field and across adjacent fields.
- **The whole-profile guardrail also bans** `fields()`, `pickle`, `__getstate__`/`__reduce__`, the `copy`
  module, and `getattr` on a profile with a computed name, under prompts/, safety/ and session/. One
  listed `fields()` site in safety/ticket_registry checks approvals, never profiles.
- **Known limits (existing redact limits, not new to profiles):**
  - An id tail, or any other value, under 32 characters with no vendor prefix and not equal to a set
    `HC_<PROVIDER>_*` value is not recognised as a key.
  - AWS `AKIA…` access-key ids (20 characters) and other vendor shapes not in redact's set are not
    recognised.
- **Tighter model rule.** On top of the telemetry rule it refuses `..`, a leading or trailing `/`, and `:`
  before a `/` (host:port/path). Gemini ids must be one URL path segment (`providers.gemini.model_ok`).
  `vendor/model`, `name:tag` and long hyphenated ids still pass.
- **Folder creation errors are fixed text.** `ensure_folder` maps mkdir and fchmod errors to the fixed
  "could not be saved" message, with no path.
- **A temp name that already exists is never touched.** The temp file is opened with `O_EXCL`, so an
  existing file or symlink at that name makes save refuse. The failure path removes only a temp file it
  created itself; before this fix it unlinked whatever was planted at that name.
  - The routing file needs no such test: it is only ever read (`read_config`), never written through
    `write_atomic`.

**Speed (measured on the dev Mac, 2026-12-17).**
- Rev 1 budgets were 2 ms for parse and 30 ms for `load_all`. They were revised at build to p95 ≤ 2.5 ms
  and ≤ 40 ms.
- Measured:
  - `parse_profile` of a max-size profile (~6,000 characters of free text): p50 ≈ 1.7 ms, p95 ≈ 2.0 ms;
  - `load_all` of 16 max-size profiles: p50 ≈ 29 ms, p95 ≈ 32 ms;
  - a typical profile: ≈ 0.1 ms.
- The secret scan dominates: redact's pattern set costs about 0.15 µs per character. `redact._plain` now
  skips NFKC for ASCII text, which changes no result.
- `hc run` doesn't load profiles, so start-up is unchanged.

**Consequences.**
- F109 (editor) shows refusals by field path.
- F110 adds `agents.persona`, the only other reader of `personality`.
- F107 resolves `key_keychain` names.
- Wiring disk profiles into runs needs the confirmation rule above.

## Amendment 2026-12-18 (F053): schema 3
Schema 3 adds `ask_before_bring_forward` (exact bool, required in a v3 file). `MIGRATIONS[2]` adds `false`
(Q11: bring-forward is on by default and always disclosed). A v2 file carrying the field is refused (unknown
field); a newer-than-3 file is refused, never guessed. `hc run` still uses the built-in `agt_cli` profile;
`--ask-before-bring-forward` can only turn the toggle on.
