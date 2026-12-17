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
  would point at it. It gets fixed, or history gets rewritten. That is the human's decision. **Every entry
  names one value by its fp** (security review LOW 3): a glob alone would hide every later value in those
  files, real keys included. In globs, `*` and `?` stay inside one path segment, `**` crosses `/`, and
  everything else is literal. The first segment must be wildcard-free, so globs like `*.py` or `**` are
  refused.
- **The deny list of names is local.** By default it lives at `~/.config/handcuffs/hygiene-deny.txt`, and it
  is refused if its realpath is a publishable file in the repo. If it is absent, the names rule is skipped
  with a note.
- **Git hardening:** every inherited `GIT_*` variable is removed. Other flags:
  - `GIT_NO_REPLACE_OBJECTS`, `GIT_NO_LAZY_FETCH`;
  - `-c core.fsmonitor=false`, `-c core.hooksPath=/dev/null`, `-c log.showSignature=false`;
  - `--no-show-signature`, `--no-mailmap`;
  - argument lists only; stderr never echoed.

  Shallow and partial clones are refused, because their history is incomplete. So is a repo with
  `info/grafts` (found with `rev-parse --git-path`), because grafts rewrite parents and can hide commits.
  Working-tree reads walk each parent directory with `O_NOFOLLOW`, so a symlinked directory is never
  followed (security review LOW 5).
- **Where it lives:** `hc.cli.hygiene`, because only `hc.cli` may spawn processes (import guardrail). That
  keeps the rule unchanged and needs no new plan.md package.
- **Speed:** a fixed 7 git processes per run. One `cat-file --batch-check` and one `--batch` are fed by a
  writer thread. **Every blob is scanned whole; there is no line dedupe.** An earlier version skipped lines a
  path already had in an earlier version, which missed matches spanning a new line and an old one (a new
  `password:` above an old value, or a new first name above an old surname). The security review and the
  evaluator showed both directions; correctness wins over speed. The speed comes from exact prefilters
  instead: each vendor shape runs only when its literal (for example `AKIA`, `whsec_`, `hooks.slack.com/`)
  is in the text, and email, URL-credential and local-path searches run only when `@`, `//` or a path stem
  is present. None of these changes what can match.

**Measured (2026-12-17, this Mac, load average 77–113 from parallel builds).**

| Scan | Time |
|---|---|
| This repo, whole-blob: 786 commits, 3,227 blobs, 1,162 worktree files | 15.8 s wall, 12.9 s user (57.7 s wall before the vendor prefilters, at load 113) |
| fast-import repo: 2,000 commits, ~20 MB of unique text | 7.4 s (measured before the dedupe change; every line there was new, so it was a whole scan already) |
| 300-commit suite test | under 0.5 s |

The bound is 30 s on this repo. The evaluator measured 15.7 s for a whole-blob scan.

**Vendor key shapes.** The official pages were fetched live on **2026-12-17**, and their content was
read as data only. Each line gives what the page states.
- Anthropic, https://platform.claude.com/docs/en/api/overview (redirected from docs.anthropic.com/en/api/overview):
  the page states `Authorization: Bearer <token>` or `x-api-key`, and **no key prefix**. `sk-ant-` stays
  covered by redact's `sk-` shape, and the assignment and bearer rules cover the headers.
- OpenAI, https://developers.openai.com/api/reference/overview#authentication (redirected from
  platform.openai.com/docs/api-reference/authentication): `Authorization: Bearer`, and **no key prefix**.
  `sk-`/`sk-proj-` stay covered by redact.
- Google API keys, https://docs.cloud.google.com/docs/authentication/api-keys (redirected from
  cloud.google.com/docs/authentication/api-keys): the page's example key starts with `AIza`, and no format
  is stated. Covered by redact.
- Google OAuth, https://developers.google.com/identity/protocols/oauth2: the page states **no token formats**.
  `ya29.`, `GOCSPX-` and `1//` refresh tokens are kept as community-observed shapes.
- AWS, https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_identifiers.html: `AKIA` is an access key
  and `ASIA` a temporary (STS) access key id. Kept as `AKIA`/`ASIA` + 16.
- Amazon Bedrock API keys, https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html: the page states
  **no prefix**. `ABSK…` (long-term) and `bedrock-api-key-…` (short-term) are kept as community-observed
  shapes.
- GitHub, https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github:
  `ghp_`, `github_pat_`, `gho_`, `ghu_`, `ghs_` and `ghr_`. All are covered (redact `gh[pousr]_`, plus
  `github_pat_`).
- Slack tokens, https://docs.slack.dev/authentication/tokens (redirected from
  api.slack.com/concepts/token-types): `xoxb-`, `xoxp-`, `xapp-`, `xoxe.xapp-` and `xwfp-`. Added `xapp-`,
  `xoxe.x…-` and `xwfp-`; redact covers `xox?-`.
- Slack webhooks, https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks (redirected from
  api.slack.com/messaging/webhooks): `https://hooks.slack.com/services/T…/B…/…`, which the page says
  "contains a secret". Added (also `triggers/` and `workflows/`).
- Stripe keys, https://docs.stripe.com/keys: secret `sk_`/`rk_` (incl. `sk_live_`, `rk_live_`, `sk_test_`,
  `sk_org_…`); publishable `pk_` is "safe to expose publicly". Covered by redact's `sk_`/`rk_`.
- Stripe webhooks, https://docs.stripe.com/webhooks: the signing secret begins with `whsec_`. Added.
- Not re-fetched this round: GitLab `glpat-`, Hugging Face `hf_`, npm `npm_`, SendGrid `SG.`, JWT (RFC 7519)
  and PEM private keys (RFC 7468).

Missing a shape only loses recall; it never prints a value.

**Consequences.** The pre-publication check is one command, `make hygiene`. Exit codes: 0 clean, 1
findings, 2 setup error, 130 Ctrl-C, 141 broken pipe. Equivalent mutants are recorded in the contract's
build notes: the tool never asks git for patches, checkout or a tty. A pre-commit hook is a possible
follow-up.
