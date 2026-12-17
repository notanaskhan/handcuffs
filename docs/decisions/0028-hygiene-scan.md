# 0028: `make hygiene` scan design

**Status:** accepted (F174, 2026-12-17)

**Context.** Before the repo goes public (launch.md L13, R15), every commit in history plus the working
tree must be checked for secrets, personal data and local absolute paths. The output goes to the human, so
it must never repeat what it found. Contract: docs/sprints/F174.md, Rev 2.

**Decision.**

- **One pattern set.** Key shapes, assignments and URL credentials come from `hc.core.redact`. Its source is
  split into named sub-patterns, and a test pins `_SECRETS.pattern` byte for byte, so masking is unchanged.
  The three are searched **separately**. In one alternation, an assignment match would hide a key inside it.
- **No generic "32+ characters" rule.** Every commit id, UUID and hash would match. In redact it is
  over-masking on purpose (ADR 0012); as a detector it is noise.
- **`secret.assign` keeps only values with a letter and a digit**, 12+ characters, not a placeholder. Without
  that filter the bare pattern gives about 550 hits at HEAD, almost all ordinary code.
- **URL credentials** need `user:password@` with a password of 4+ characters that is not a placeholder.
- **Emails:** noreply addresses, RFC 2606/6761 reserved domains, the SSH user `git`, and "TLDs" that are file
  extensions are exempt. `<local>@<host>.dev.md` is read as a file name holding `<local>@<host>.dev`.
- **Output:** rule, commit (or `worktree`/`ref`), masked and escaped path, line, `fp`. `fp` is the first 12
  hex of `sha256("hc-hygiene-v1\0" + rule + "\0" + value)`. **Known limit:** someone holding the output can
  guess a short email or name from its fp by trying candidates. The output is local and for the human only.
- **Allow-list `.hygiene-allow` is for intentionally fake test data only. Real personal data (emails, names,
  local paths of real people) is never allow-listed by fp in a public repo**, because the committed file
  would point at it. It gets fixed, or history gets rewritten. That is the human's decision. Value rules
  (`pii.*`, `path.local`) and pseudo-paths need an fp. The first glob segment must be wildcard-free, so
  globs like `*.py` or `**` are refused.
- **The deny list of names is local.** By default it lives at `~/.config/handcuffs/hygiene-deny.txt`, and it
  is refused if its realpath is a publishable file in the repo. If it is absent, the names rule is skipped
  with a note.
- **Git hardening:** every inherited `GIT_*` variable is removed. Other flags:
  - `GIT_NO_REPLACE_OBJECTS`, `GIT_NO_LAZY_FETCH`;
  - `-c core.fsmonitor=false`, `-c core.hooksPath=/dev/null`, `-c log.showSignature=false`;
  - `--no-show-signature`, `--no-mailmap`;
  - argument lists only; stderr never echoed.

  Shallow and partial clones are refused, because their history is incomplete.
- **Where it lives:** `hc.cli.hygiene`, because only `hc.cli` may spawn processes (import guardrail). That
  keeps the rule unchanged and needs no new plan.md package.
- **Speed:** a fixed 7 git processes per run. One `cat-file --batch-check` and one `--batch` are fed by a
  writer thread. **Line dedupe in history:** a line this path already had in an earlier blob version is not
  scanned again. Its findings were already recorded at the earlier commit, and the first commit wins
  anyway. Lines are keyed by Python's 64-bit `hash((path, line))` within one run; a collision (odds about
  n²/2⁶⁴) would skip one line. Working-tree files are always scanned whole. Small substring prefilters (`@`,
  `//`, path stems) skip regexes that can't match.

**Measured (2026-12-17, this Mac, loaded by parallel builds).**

| Scan | Time |
|---|---|
| This repo: 752 commits, 3,028 blobs, 1,159 worktree files | 4.1 s (34 s before the line dedupe) |
| fast-import repo: 2,000 commits, ~20 MB of unique text | 7.4 s |
| 300-commit suite test | under 0.5 s |

**Vendor key shapes.** These are taken from vendor documentation and public prefix announcements:
- AWS access key ids (`AKIA`/`ASIA`): https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_identifiers.html
- GitHub tokens (`github_pat_`, `gh?_`): https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github#githubs-token-formats
- GitLab (`glpat-`): https://docs.gitlab.com/ee/security/tokens/
- Hugging Face (`hf_`): https://huggingface.co/docs/hub/security-tokens
- npm (`npm_`): https://docs.npmjs.com/about-access-tokens
- Google OAuth (`ya29.`, `GOCSPX-`): https://developers.google.com/identity/protocols/oauth2
- SendGrid (`SG.`): https://www.twilio.com/docs/sendgrid/ui/account-and-settings/api-keys
- JWT: RFC 7519
- PEM private keys: RFC 7468

The links were not fetched again in the offline build session. The security review should confirm the
shapes. Missing a shape only loses recall; it never prints a value.

**Consequences.** The pre-publication check is one command, `make hygiene`. Exit codes: 0 clean, 1
findings, 2 setup error, 130 Ctrl-C, 141 broken pipe. Equivalent mutants are recorded in the contract's
build notes: the tool never asks git for patches, checkout or a tty. A pre-commit hook is a possible
follow-up.
