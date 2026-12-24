# handcuffs dev commands. All tests run offline with fakes (CLAUDE.md).
.PHONY: relaunch test test-serial test-brain test-brain-serial test-client lint lint-brain lint-client bench hygiene fixture \
	fixture-electron-like demo demo-clean app-dev sign-identity sign-check \
	app-release dmg speed-report

# pytest-xdist worker count for test-brain (ADR 0029). Override: `make test PYTEST_WORKERS=4`.
PYTEST_WORKERS ?= auto

test: test-brain test-client

# Same suite, one process, no xdist: the fallback when a parallel run needs bisecting (ADR 0029).
test-serial: test-brain-serial test-client

# Each run gets its own basetemp: parallel sessions in other worktrees prune the shared
# $TMPDIR/pytest-of-$USER, which made tests flaky. Removed afterwards; pytest's exit status is kept.
# hc-client is built first: the batch A session-end e2e spawns the real binary (offline, HC_STOP_TAP=off).
# Two passes (ADR 0029): everything not marked `timing` on xdist workers, then the `timing` tests (wall-clock
# budgets) serially so they never share the CPU with the workers. Both always run; either failing fails.
test-brain:
	cd app && swift build --product hc-client && swift build --product hc-clock-check
	@base=$$(mktemp -d "$${TMPDIR:-/tmp}/hc-pytest.XXXXXX") && \
	uv run --locked pytest -n $(PYTEST_WORKERS) --dist worksteal -m "not timing" --basetemp="$$base/p"; par=$$?; \
	uv run --locked pytest -p no:xdist -m timing --basetemp="$$base/s"; ser=$$?; \
	if [ -n "$$base" ]; then chmod -R u+rwx "$$base" 2>/dev/null; rm -rf "$$base"; fi; \
	if [ $$par -ne 0 ]; then exit $$par; fi; exit $$ser

test-brain-serial:
	cd app && swift build --product hc-client && swift build --product hc-clock-check
	@base=$$(mktemp -d "$${TMPDIR:-/tmp}/hc-pytest.XXXXXX") && \
	uv run --locked pytest -p no:xdist --basetemp="$$base/t"; status=$$?; \
	if [ -n "$$base" ]; then chmod -R u+rwx "$$base" 2>/dev/null; rm -rf "$$base"; fi; exit $$status

# The differential corpus is generated into app/.build (never the repo), then both Swift test targets run.
test-client:
	uv run --locked python tools/gen_protocol_corpus.py
	cd app && swift test

lint: lint-brain lint-client

lint-brain:
	uv run --locked ruff check --no-cache brain tests tools/live
	uv run --locked ruff format --no-cache --check brain tests tools/live
	uv run --locked mypy

lint-client:
	cd app && swift build -Xswiftc -warnings-as-errors
	# Explicit file list: --recursive silently checks nothing inside .claude/worktrees/* (agent worktrees).
	swift format lint --strict $$(find app/Sources app/Tests -name '*.swift' -not -path '*/.build/*')

# F139 minimal launch bench (docs/sprints/F139.md, ADR 0026): synthetic, offline, on fakes; not a real-world
# benchmark. Installs the offline guard itself. Writes bench/results/launch.{json,md} (gitignored); the
# committed record is docs/benchmarks.md. The full harness (1 and 2 agents, profiles) stays F099.
bench:
	uv run --locked python bench/launch.py

# ADR 0086: p50/p90 end of speech -> first action per model role and per-step time by route, from the local
# steps log (~/Library/Logs/handcuffs/steps-*.jsonl; read-only, no network). `make speed-report DIR=...`.
speed-report:
	uv run --locked python -m hc.cu.speed_report $(DIR)

# F174 pre-publication scan (docs/sprints/F174.md, ADR 0028): every commit on --all, tags, refs and the working
# tree, for secrets, personal data and local paths. Reports file and commit, never the value. Exit 1 means
# findings for the human; it never rewrites history. Local deny list: ~/.config/handcuffs/hygiene-deny.txt.
hygiene:
	uv run --locked python -m hc.cli.hygiene

fixture:
	app/Support/make-fixture-app.sh

# F065 manual check target: a self-made AppKit app that keeps Electron's AXManualAccessibility contract.
fixture-electron-like:
	app/Support/make-electron-like-app.sh

# F165 demo state (docs/sprints/F165.md, ADR 0034): a dry run unless LIVE is exactly 1 *on the command line*
# and DRY is empty. LIVE=0, LIVE=yes, LIVE=1 from the environment and LIVE=1 DRY=1 stay dry runs. A live
# run still asks for a typed y at a tty. It only touches ~/Library/Application Support/handcuffs/handcuffs-demo.
# GNU make counts LIVE=1 inside an inherited MAKEFLAGS (environment, or a parent `make ... LIVE=1`) as
# "command line", so any LIVE in the MAKEFLAGS this make was started with also forces a dry run. $(shell)
# sees the starting environment on make 3.81 (macOS); a make that exports MAKEFLAGS to $(shell) (4.4+)
# stays dry, which is the safe side: run `uv run python -m hc.cli.demo reset --live` there.
DEMO_ENV_MAKEFLAGS := $(shell printenv MAKEFLAGS)
DEMO_LIVE := $(if $(DRY)$(findstring LIVE,$(DEMO_ENV_MAKEFLAGS)),,$(if $(filter command line,$(origin LIVE)),$(if \
	$(filter-out 1,$(LIVE)),,$(if $(filter 1,$(words $(LIVE))),--live))))

demo:
	uv run --locked python -m hc.cli.demo reset $(DEMO_LIVE)

demo-clean:
	uv run --locked python -m hc.cli.demo clean $(DEMO_LIVE)

# F101 menu-bar app dev bundle (app/.build/handcuffs-dev.app): signed by app/Support/sign.sh (HC_SIGNING_MODE
# or app/Support/signing.conf, committed as the self-signed `handcuffs dev` identity, F106), checked, then moved
# into place. Without the identity: `HC_SIGNING_MODE=adhoc make app-dev` (grants then reset on every rebuild).
app-dev:
	app/Support/make-menubar-app.sh

# Quit the running app and open the new build through Finder (correct privacy attribution). Use after every rebuild.
relaunch:
	app/Support/relaunch.sh

# F106 (ADR 0057): creates the stable self-signed signing identity in the login keychain. A HUMAN runs this once,
# in Terminal at the Mac (it needs a terminal and the name typed back); never an agent, a test or CI.
sign-identity:
	env -u HC_SIGN_TEST_ROOT -u HC_SECURITY -u HC_OPENSSL -u HC_CODESIGN -u HC_SIGN_ENTITLEMENTS app/Support/make-dev-identity.sh

# F106: reports how every bundle in app/.build is signed and whether privacy grants survive a rebuild. Read-only.
sign-check:
	env -u HC_SIGN_TEST_ROOT -u HC_SECURITY -u HC_OPENSSL -u HC_CODESIGN -u HC_SIGN_ENTITLEMENTS app/Support/sign-check.sh

# F159 (ADR 0064): the standalone app app/.build/handcuffs.app with the bundled CPython brain (no repo, no uv).
# Downloads the pinned runtime once (checksum-verified) and the locked wheels. HC_RELEASE_SIGNING_MODE, default adhoc.
app-release:
	app/Support/make-release-app.sh

# F160: app/.build/dmg/handcuffs-<version>-not-notarized.dmg (+ .sha256): the app and an Applications link.
dmg: app-release
	app/Support/make-dmg.sh
