# Hygiene triage (2026-12-17)

Pre-release triage of `make hygiene` (F174, ADR 0028). This file holds masked findings only: rule, commit,
path, fp. It never holds a matched value. Rewriting history is the human's decision. Nothing here rewrites it.

## Counts

| Run | Findings shown | Allowed by `.hygiene-allow` |
|---|---|---|
| Before triage (main at b478903) | 148 | 26 |
| After triage (branch `hygiene-triage`) | 3 | 170 |

Before, by rule: `secret.key` 64, `secret.assign` 48, `path.local` 34, `pii.email` 2. Of these, 70 were in the
working tree and 78 were in history (most also at HEAD).

## What was done

- **FAKE (allow-listed, 59 entries, one fp each).** Each value was read in place. All are synthetic test or
  fixture data: values labelled FAKE, notreal, DUMMY, test, CANARY or SECRET, zero-padded keys,
  sequential or descending hex, and redaction-test patterns. Also allow-listed:
  - Code false positives, where `secret.assign` matched a code expression rather than a value: test rig
    calls, `secrets.token_hex(32)`, and one history-only line in `brain/hc/lang/parser.py`.
  - Placeholder HOME paths in tests (`nobody`, `me`, a one-letter name). They were already neutral, so
    they stay as they are.
  - One `pii.email` hit. It is a made-up `user:pw@host` URL credential in a price-source test, not an
    address.
- **PATH (fixed in the working tree).** `docs/batches/batch-a.md` had a real local absolute path to the repo
  checkout on 11 lines. Those lines now use `$HC_REPO`, set once from `$HOME`. This is a doc for the human
  only, so behaviour is unchanged.
- **REAL secrets: none found.** No finding looked like a real credential.

## Remaining findings

| Rule | Commit | Masked path:line | fp | Classification | Recommended action |
|---|---|---|---|---|---|
| path.local | 905ddfadf7f5 | docs/batches/batch-a.md:48 | 6be97f81c940 | PATH, real local path of the maintainer; history only (fixed at HEAD on this branch) | Human decides: accept the path in public history, or rewrite history (the file was touched by 905ddfa, 2adc70a and 2b5183d, plus any later edits) before going public. It must not be allow-listed (ADR 0028). |
| path.local | 0831c51e7e34 | app/Tests/HCAppCoreTests/Fakes.swift:201 | 86e28aae007f | UNSURE; history only. It is a HOME value in a test fake. Its fp differs from every known placeholder (`nobody`, `me`, the one-letter name, `someone`), and the value does not contain the maintainer's account name. | The human looks with `git show 0831c51e7e34:app/Tests/HCAppCoreTests/Fakes.swift` (line 201). If it is a made-up name, add an allow entry. If it is a real person's, rewrite or accept it. |
| path.local | 0831c51e7e34 | app/Tests/HCAppCoreTests/SessionHostTests.swift:221 | 6e4b3a65a0ef | UNSURE; history only. It is a HOME value in a test env and has the same profile as the row above. | Same as the row above (line 221). |

The working tree has no findings left. All three remaining items are history only.

## Notes for the human

- The names rule was skipped because there is no local deny list at `~/.config/handcuffs/hygiene-deny.txt`.
  Create one, then run `make hygiene` again before release to check names in history.
- Commit author and committer emails are not part of this scan. Check them separately (for example with
  `git log --format='%ae %ce' | sort -u`) before publishing.
- Allow entries use `tests/**`, `app/Tests/**` and `protocol/fixtures/**` only together with one fp, so a
  new value in those trees is still reported.
