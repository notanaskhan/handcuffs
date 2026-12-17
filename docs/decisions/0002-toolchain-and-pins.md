# 0002 — Toolchain and pinned versions (skeleton)

Date: 2026-12-16 · Status: accepted

## Decision
- **Python**: `requires-python >=3.14,<3.15`, `.python-version` = 3.14. Plan Q13 named 3.14.11, but this Mac has Homebrew 3.14.3 and uv 0.7.19 can't download 3.14.11. Any 3.14.x is accepted; `uv.lock` pins every package.
- **Python packages** (latest on PyPI, checked 2026-12-16, plan Q14 approved): httpx 0.29.0, pydantic 2.14.4; dev: pytest 9.2.0, pytest-asyncio 1.5.0, jsonschema 4.26.0, ruff 0.17.7, mypy 2.4.1; build: hatchling 1.33.0. Package `hc` lives in `brain/hc`, CLI `hc`.
- **Swift**: swift-tools-version 6.1, platform `.macOS("26.0")` (Q12), Swift Testing (bundled), `swift format` (bundled) with 4-space indent, line length 110.
- **CI** (human direction 2026-12-16): brain lint + tests on `ubuntu-24.04` for every push (uv cache keyed on `uv.lock`); Swift lint/build/tests on `macos-26` only for pull requests, nightly and manual runs (SwiftPM `.build` cache). Actions pinned by commit SHA: actions/checkout v7.0.1 (`3d3c42e`), astral-sh/setup-uv v10.4.2 (`36300ba`), actions/cache v6.1.0 (`55cc834`). **Workflow disabled during the initial speedrun**; the local `make lint test` after every change is the gate, and each completed feature is pushed.
- **Local suite budget**: full `make lint test` stays under 2 minutes.

## Known gap (closed 2026-12-17)
The Command Line Tools used to ship Swift 6.1 with the macOS 15.5 SDK, so macOS 26-only APIs (`SpeechAnalyzer`, newer ScreenCaptureKit) didn't compile. **Closed:** the human installed Command Line Tools for Xcode 27.3 (no full Xcode). A `SpeechAnalyzer` reference now type-checks against a macOS 26.0 deployment target.

## Toolchain (2026-12-17)
- Command Line Tools for Xcode 27.3 (`pkgutil --pkg-info=com.apple.pkg.CLTools_Executables`: 27.3.0.0.1796019205), at `/Library/Developer/CommandLineTools`.
- `swift --version`: Apple Swift version 6.4.4 (swiftlang-6.4.4.3.6 clang-2100.5.3.3), swift-driver 1.168.6.
- SDK: macOS 27.3 (`xcrun --show-sdk-version`).
- `swift format --version`: 6.4.4. Its `lint --strict` found nothing new.
- No offline Apple release notes; versions above are from the tools themselves.

Fallout fixed on branch `toolchain-27`:
- **SILGen crash**: Swift 6.4.4 crashes on a typed-throws closure inside the `??` autoclosure (`HCClient/ObserveService`). Now if/else.
- **`@State` is a macro** in SDK 27.3, and its `SwiftUIMacros` plugin ships only with Xcode. The CLT has only `ObservationMacros` and `SwiftMacros`. FixtureApp keeps its `@Observable` model in a plain `let`. Don't use SwiftUI macros (`@State`, `@Entry`, `#Preview`, `@Previewable`) while we build with the CLT. Property wrappers (`@Bindable`, `@NSApplicationDelegateAdaptor`) still compile.
- **Linker warnings** `ld: warning: search path '…/CommandLineTools/Developer/Library/Frameworks' not found` (and `…/Developer/usr/lib`) come from SwiftPM's default search paths. They are ld warnings, so `-warnings-as-errors` ignores them, and they are harmless.
- **Test fd races** (F033 tests, made visible by the new toolchain's scheduling; no product change):
  - `ClientProcessTests` spawned `hc-client` without `POSIX_SPAWN_CLOEXEC_DEFAULT`. The child inherited socketpair ends from tests running in parallel, so `LifecycleTests.writeToAClosedPeerErrorsAndFiresPeerLost` never saw its peer close. The spawn now inherits only stdin, stderr and the token pipe.
  - Even with close-on-exec, a child briefly holds a copy of every fd during the spawn call. `lsof` right after a failure showed a clean child. Probes that close one end and expect `EPIPE` (`SessionTokenTests.fdIsClosedAfter*`, `SocketTests.writeToAClosedPeerReturnsEPIPEInsteadOfSignalling`) flaked about 1 run in 20 under load. Test-side `spawnGate` lock: spawns and close-then-probe sequences never overlap. 60 stressed runs were green.

## Links
- https://pypi.org/project/httpx/ · https://pypi.org/project/pydantic/ · https://pypi.org/project/pytest/ · https://pypi.org/project/pytest-asyncio/ · https://pypi.org/project/jsonschema/ · https://pypi.org/project/ruff/ · https://pypi.org/project/mypy/ · https://pypi.org/project/hatchling/
- https://github.com/actions/runner-images (macos-26 labels) · https://github.com/actions/checkout/releases/tag/v7.0.1 · https://github.com/astral-sh/setup-uv/releases/tag/v10.4.2
