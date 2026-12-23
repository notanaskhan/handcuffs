# handcuffs

A voice + screen agent for macOS. Hold **⌃⌥V**, say what you want, and **Atlas** does it in your real apps with a
visible cursor: open apps, browse, search, play and pause media, make notes. It asks once before anything that
sends or spends, refuses passwords, card numbers and CAPTCHAs, and stops on double-Esc.

## Status / what works

**v0.1 public preview: early, unsigned, not notarized.** Honest state:

- **Expected to work** (the v0.1 basics): open / switch / quit apps; go to a URL; new tab, close tab, scroll, back,
  reload; YouTube search → play first result → pause / resume; Finder → Downloads; a new note with given text.
- **Being built** (works sometimes): web answers, Music / Spotify, Calendar and Reminders, window layout, Finder
  file moves, AI assistants, email / messaging drafts (sends always ask), multi-step web, bookings up to payment.
- **Not yet**: multi-turn corrections ("no, I meant…", "again", "undo"), scheduling, multiple agents.

Every scenario, its status and the release order: [docs/scenarios.md](docs/scenarios.md). They're checked in a
macOS VM by the live harness ([docs/live/README.md](docs/live/README.md)).

**Models:** Anthropic first. Atlas uses Claude computer use through **your own API key** (stored in the Keychain),
behind a provider interface so other computer-use models can follow. A typical task costs about 0.5–3 ¢.

**Privacy:** to act, Atlas sends screenshots and the task to Anthropic under your key. No handcuffs server, no
telemetry. handcuffs' own windows and password managers are never captured; Private mode limits capture to one
app.

## Install

Download the DMG from the release, then follow [docs/release-notes/v0.1.md](docs/release-notes/v0.1.md): drag to
Applications, open it, then **System Settings → Privacy & Security → Open Anyway** (the build is unsigned).
Requires macOS 26 on Apple silicon.

## Build from source

```sh
./init.sh          # pinned deps, lint, tests (offline)
make app-dev       # the menu-bar app for development
make dmg           # app/.build/dmg/handcuffs-<version>-not-notarized.dmg (+ .sha256)
uv run hc run "open Calculator"   # the CLI (dry-run by default)
```

How we build: [CLAUDE.md](CLAUDE.md), [docs/workflow.md](docs/workflow.md). Safety policy: [docs/policy.md](docs/policy.md).

## License

Apache-2.0 (docs/launch.md § P); the LICENSE file ships with the public snapshot.
