# 0002 — Toolchain and pinned versions (skeleton)

Date: 2026-12-16 · Status: accepted

## Decision
- **Python**: `requires-python >=3.14,<3.15`, `.python-version` = 3.14. Plan Q13 named 3.14.11, but this Mac has Homebrew 3.14.3 and uv 0.7.19 can't download 3.14.11. Any 3.14.x is accepted; `uv.lock` pins every package.
- **Python packages** (latest on PyPI, checked 2026-12-16, plan Q14 approved): httpx 0.29.0, pydantic 2.14.4; dev: pytest 9.2.0, pytest-asyncio 1.5.0, jsonschema 4.26.0, ruff 0.17.7, mypy 2.4.1; build: hatchling 1.33.0. Package `hc` lives in `brain/hc`, CLI `hc`.
- **Swift**: swift-tools-version 6.1, platform `.macOS("26.0")` (Q12), Swift Testing (bundled), `swift format` (bundled) with 4-space indent, line length 110.
- **CI** (human direction 2026-12-16): brain lint + tests on `ubuntu-24.04` for every push (uv cache keyed on `uv.lock`); Swift lint/build/tests on `macos-26` only for pull requests, nightly and manual runs (SwiftPM `.build` cache). Actions pinned by commit SHA: actions/checkout v7.0.1 (`3d3c42e`), astral-sh/setup-uv v10.4.2 (`36300ba`), actions/cache v6.1.0 (`55cc834`). **Workflow disabled during the initial speedrun**; the local `make lint test` after every change is the gate, and each completed feature is pushed.
- **Local suite budget**: full `make lint test` stays under 2 minutes.

## Known gap
The local Command Line Tools ship Swift 6.1 with the **macOS 15.5 SDK** (machine runs macOS 27.2). Building with a macOS 26 deployment target works, but macOS 26-only APIs (`SpeechAnalyzer`, newer ScreenCaptureKit) won't compile until the human installs Command Line Tools 27.3 (offered by Software Update) or Xcode. Needed before the audio/capture features, not for Phase 1.

## Links
- https://pypi.org/project/httpx/ · https://pypi.org/project/pydantic/ · https://pypi.org/project/pytest/ · https://pypi.org/project/pytest-asyncio/ · https://pypi.org/project/jsonschema/ · https://pypi.org/project/ruff/ · https://pypi.org/project/mypy/ · https://pypi.org/project/hatchling/
- https://github.com/actions/runner-images (macos-26 labels) · https://github.com/actions/checkout/releases/tag/v7.0.1 · https://github.com/astral-sh/setup-uv/releases/tag/v10.4.2
