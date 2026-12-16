# handcuffs dev commands. All tests run offline with fakes (CLAUDE.md).
.PHONY: test test-brain test-client lint bench

test: test-brain test-client

test-brain:
	uv run --locked pytest

test-client:
	cd app && swift test

lint:
	uv run --locked ruff check brain tests
	uv run --locked ruff format --check brain tests
	uv run --locked mypy
	cd app && swift build -Xswiftc -warnings-as-errors
	swift format lint --strict --recursive app/Sources app/Tests

bench:
	@echo "No benchmarks yet: the harness arrives with its features (plan.md section 10)."
