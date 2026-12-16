# handcuffs dev commands. All tests run offline with fakes (CLAUDE.md).
.PHONY: test test-brain test-client lint lint-brain lint-client bench fixture

test: test-brain test-client

test-brain:
	uv run --locked pytest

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

bench:
	@echo "No benchmarks yet: the harness arrives with its features (plan.md section 10)."

fixture:
	app/Support/make-fixture-app.sh
