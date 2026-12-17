# handcuffs dev commands. All tests run offline with fakes (CLAUDE.md).
.PHONY: test test-brain test-client lint lint-brain lint-client bench hygiene fixture fixture-electron-like

test: test-brain test-client

# Each run gets its own basetemp: parallel sessions in other worktrees prune the shared
# $TMPDIR/pytest-of-$USER, which made tests flaky. Removed afterwards; pytest's exit status is kept.
# hc-client is built first: the batch A session-end e2e spawns the real binary (offline, HC_STOP_TAP=off).
test-brain:
	cd app && swift build --product hc-client
	@base=$$(mktemp -d "$${TMPDIR:-/tmp}/hc-pytest.XXXXXX") && \
	uv run --locked pytest --basetemp="$$base/t"; status=$$?; \
	if [ -n "$$base" ]; then chmod -R u+rwx "$$base" 2>/dev/null; rm -rf "$$base"; fi; exit $$status

# The differential corpus is generated into app/.build (never the repo), then both Swift test targets run.
test-client:
	uv run --locked python tools/gen_protocol_corpus.py
	cd app && swift test

lint: lint-brain lint-client

lint-brain:
	uv run --locked ruff check brain tests
	uv run --locked ruff format --check brain tests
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

# F174 pre-publication scan (docs/sprints/F174.md, ADR 0028): every commit on --all, tags, refs and the working
# tree, for secrets, personal data and local paths. Reports file and commit, never the value. Exit 1 means
# findings for the human; it never rewrites history. Local deny list: ~/.config/handcuffs/hygiene-deny.txt.
hygiene:
	uv run --locked python -m hc.devtools.hygiene

fixture:
	app/Support/make-fixture-app.sh

# F065 manual check target: a self-made AppKit app that keeps Electron's AXManualAccessibility contract.
fixture-electron-like:
	app/Support/make-electron-like-app.sh
