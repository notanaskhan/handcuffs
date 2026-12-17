# handcuffs dev commands. All tests run offline with fakes (CLAUDE.md).
.PHONY: test test-brain test-client lint lint-brain lint-client bench fixture fixture-electron-like

test: test-brain test-client

# Each run gets its own basetemp: parallel sessions in other worktrees prune the shared
# $TMPDIR/pytest-of-$USER, which made tests flaky. Removed afterwards; pytest's exit status is kept.
test-brain:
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

# The full harness arrives with its features (plan.md section 10, F099/F100). Until then: the F090 L1
# micro-bench, warm vs cold ttft over an in-process Unix-socket server (offline), recorded, not asserted.
bench:
	uv run --locked python bench/warm_l1.py

fixture:
	app/Support/make-fixture-app.sh

# F065 manual check target: a self-made AppKit app that keeps Electron's AXManualAccessibility contract.
fixture-electron-like:
	app/Support/make-electron-like-app.sh
