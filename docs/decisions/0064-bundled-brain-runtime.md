# 0064 — Bundled brain runtime (F159) and the DMG (F160)

Date: 2026-12-22 · Status: accepted (ship-fast, human 2026-12-22; L4 runtime approved by the human's "proper standalone product" direction)

## Decision
- **Runtime**: python-build-standalone release **20261215**, CPython **3.14.11** (ADR 0002: 3.14.x),
  `cpython-3.14.11+20261215-aarch64-apple-darwin-install_only_stripped.tar.gz`,
  SHA-256 `31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c` (the release's `SHA256SUMS` and the
  GitHub asset digest agreed, checked 2026-12-22; latest release at that time). Pinned in
  `app/Support/brain-runtime.conf`; every build re-verifies the (cached) archive and deletes it on a mismatch.
  Only the documented extraction (`tar -xzf`) runs; nothing in the archive is executed except the verified
  interpreter (to precompile). Docs: https://github.com/astral-sh/python-build-standalone/releases/tag/20261215 ·
  https://gregoryszorc.com/docs/python-build-standalone/main/running.html (archive flavours). arm64 only (this
  Mac); an x86_64 build needs a second pinned archive.
- **Layout** (`make app-release` → `app/.build/handcuffs.app`):
  `Contents/MacOS/{HCMenuBar,hc-client}`, `Contents/Resources/handcuffs_HCProtocol.bundle` (SwiftPM resources:
  `Bundle.module` looks in `Bundle.main.resourceURL`), `Contents/Resources/brain/python` (pruned: one binary
  `bin/python3.14`, no headers, Tcl/Tk, IDLE, pip, ensurepip, config, tests). Dependencies: `uv export --locked
  --no-dev`, installed by hash as wheels only (`--require-hashes --only-binary :all:`), into the interpreter's
  site-packages; the brain is `brain/hc` copied as committed. Everything is precompiled as unchecked-hash `.pyc`
  with paths rewritten to `/brain/...`; Swift binaries are `strip -S`'d (debug-map stabs named build paths).
- **Spawn**: Info.plist `HCBrainRuntime = brain/python/bin/python3.14` (relative to Resources; no `..`, no
  symlink, owner/mode checks like F101's) and no `HCBrainExecutable`. The app runs
  `<python> -I -B -m hc.entry session`: `-I` ignores PYTHON* and the user site, `-B` never writes into the signed bundle.
  The app names its own signed client to the brain as `HC_CLIENT_PATH` (computed from `Bundle.main`, only inside
  an `.app`, never copied from the app's environment); the release brain also finds `Contents/MacOS/hc-client`
  from its own file location (`hc.cli.spawn.bundled_client`). `make app-dev` bundles hc-client the same way, so
  the dev app no longer spawns the loose, cdhash-signed `app/.build/debug/hc-client` that lost its grants.
- **Host detection** (`hc.cli.host.interpreter_bundles`): only an app whose `Contents/MacOS/<exe>` *is* the
  interpreter (Python.app) counts as an interpreter app. handcuffs.app carries its interpreter in Resources, so it
  is the brain's host (and a self id) — otherwise every bundled app session was refused with "couldn't tell which
  app hosts this terminal".
- **Signing**: `sign.sh` signs nested Mach-Os inside-out first (same identity), then the bundle as before.
  `hc-client` gets the hardened runtime; the interpreter and its extension modules do **not**: library validation
  would refuse ad hoc / self-signed modules (no Team ID). This is the hardened-runtime exception F158 asks an ADR
  for; Developer ID mode (team-signed modules) can turn it on, or use `disable-library-validation`, when it lands.
- **Client identity**: `sign.sh` signs `Contents/MacOS/hc-client` with `--identifier <app id prefix>.client`
  (`dev.handcuffs.client`) and, in self-signed mode, checks its DR is
  `identifier "dev.handcuffs.client" and certificate leaf = H"<sha1>"`, as stable as the app's.
- **Quit on SIGTERM**: the signal source hands the quit to `RunLoop.main.perform`; calling `terminate` inside
  the source's main-queue block deadlocked AppKit's `.terminateLater` wait (the host's reply never ran).
- **Release signing until F158**: `HC_RELEASE_SIGNING_MODE`, default `adhoc`; `self-signed:handcuffs dev` is
  refused (ADR 0057 (e): the dev identity never signs a release). Ad hoc means TCC grants reset per update (L27).
- **DMG** (`make dmg`, F160): `hdiutil create -fs APFS -format UDZO` from a folder with exactly `handcuffs.app`
  (ditto) and an `/Applications` symlink, `hdiutil verify`, then `<name>.dmg.sha256`. Name
  `handcuffs-<CFBundleShortVersionString>-not-notarized.dmg` (no Developer ID mode exists yet).
- **Scan**: `tools/bundle_scan.py` fails the build on tests, dev dependencies, check tools (`hc-*` except
  `hc-client`), key files (except certifi's public CA bundle), secret-looking strings, the repo path or `$HOME`.

## Measured (2026-12-22, this Mac)
App 71 MB on disk (brain 65 MB), DMG 39 MB. Bundled brain spawn → `ready` on the app channel (hc-client
connected): p50 ≈ 330 ms over 7 runs (`python -I -B -m hc.entry session` with fds 3/4, outside the repo).
