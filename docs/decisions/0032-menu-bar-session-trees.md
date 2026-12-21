# 0032 — The menu-bar app supervises one session tree at a time

**Status:** proposed (F101, 2026-12-17). Contract: docs/sprints/F101.md (Rev 1–3, plus the Rev 3.1 build notes).

**Context.** The v1.0 launch form is a menu-bar app (launch.md § 2 step 4). Plan § 1 says the app spawns the brain.
F036 (ADR 0030) makes the client arm at most once per process (`idle → armed → ended`); its guardrail G9 names
"the menu-bar app's long-lived client" as the place that would break this. The client checks that the brain is its
parent, and the brain only accepts the child it spawned with the one-time token (ADR 0003). Stop must work while
the brain hangs (spec S-7, US-7). Quit and crash must not leave anything behind.

## Decision

**The app is a supervisor, never the client.**
- Process model: `HCMenuBar → hc session (brain) → hc-client`. One brain plus its one client is a **session tree**.
  The app hosts at most one tree at a time.
- Each tree is its own session and process group. The app spawns the brain with
  `POSIX_SPAWN_SETSID | POSIX_SPAWN_CLOEXEC_DEFAULT`, so the brain leads a new session with pgid = its pid and has
  no controlling terminal. `spawn_client` never detaches the client (guardrail G-B3).
- A tree runs any number of tasks while it stays in Rehearsal.
  - It ends on any stop: the menu, the gesture, the brain, a lost peer, an error, or `bye`/EOF.
  - When it has ended and its group is confirmed gone, the app spawns a fresh one.
  - **A Live period only ever happens inside one tree, and a tree never re-arms.** F120 spawns a fresh tree for
    each Live period and retires it when Live ends.
  - So ADR 0030 holds unchanged, and so does G9.
- The app never builds a latch, a ledger, `LiveArming` or a `StopController`. Guardrail G-A1 keeps it from
  linking HCClient, HCStop, HCInput or the sensing targets.

**Two private descriptors, inherited at spawn, and nothing else.**
- **The app channel** (`HC_APP_FD`, fd 3) is one end of an `AF_UNIX` stream socketpair. It carries NDJSON in a
  separately versioned schema (`protocol/app/`, v1).
  - app → brain: `task`, `stop`, `bye`.
  - brain → app: `state`, `ended`.
  - There is no live, arm or consent field.
  - EOF on it is the brain's lifeline. The brain stops and closes normally. A reader thread also hard-exits it
    2 s later if the event loop hangs.
- **The stop line** (`HC_APP_STOP_FD`, fd 4) is the read end of a pipe made fresh for each tree.
  - The brain passes it to its client with `pass_fds`, closes its own copy right after the spawn, and never reads
    it (guardrail G-B1).
  - A byte on it makes the client run `StopTapMonitor.manualStop()`, which is the double-Esc path with source
    `button`.
  - EOF on it (the app is gone) means a stop, then the client leaves.

**Stop, fastest first, never waiting on the brain.**
1. The click's first effect is a synchronous, non-blocking one-byte write to the stop line. The write end is
   `O_NONBLOCK` with `F_SETNOSIGPIPE`.
2. Then `stop{}` goes out on the channel. That write is non-blocking too, through a bounded outbox.
3. Then a watchdog: TERM to the group at 2.0 s, KILL 0.5 s later.

The Stop item is always present and enabled.

**When a group counts as gone (Rev 3).**
- `killpg(pgid, 0)` returns `ESRCH` → gone.
- It returns `EPERM` → gone **only after the leader's dispatch `.exit` source has fired**. That case is the
  unreaped zombie leader as the only member: the tree is all same-uid, so any live member answers 0.
- Anything else → alive.

Nothing is reaped before the group is gone, so the pgid can't be reused under a signal. Nothing signals a gone
group again. Respawn and the indicator reset both wait for this state.

**The indicator.**
- It shows Live while (the tree was spawned Live-capable, or it ever reported Live) and its group is not gone.
  Brain reports can only raise it.
- Nothing persists the mode.
- In F101, spawning Live-capable is impossible because `SessionSpec` has only `brain` and `env`. An unexpected Live
  report stops the tree.

**`hc run` while the app runs.** It is refused with exit 7 plus the fixed line
"hc: if the menu-bar app is running, quit it or use it instead." It does not get a separate run dir.
- The one run-dir lock is the "one brain, one stop domain" rule.
- Two run dirs would mean two brains and two clients with independent stops, and potentially two Live periods. That
  contradicts single-agent v1 and "one stop stops everything" (brief § 4.2, S-7).
- On the app side, exit 7 is retried with backoff (1, 2, 4, then every 10 s) and is never counted as a crash.

**Quit** runs these steps, then calls `reply(toApplicationShouldTerminate: true)` exactly once:
1. the stop byte, unless a Stop already wrote it;
2. `bye`;
3. `SHUT_WR`;
4. TERM at 1.5 s, or earlier if a Stop's watchdog is sooner;
5. KILL 0.5 s after that.

The reply comes when the group is gone, or at the cap. Nothing respawns once quitting.

**Confirmations in app trees.**
- The brain has no controlling terminal (SETSID).
- `hc session` uses `AppTreePrompter`, which answers `UNAVAILABLE` (cancel) for every prompt.
- `hc session` never imports the terminal prompter or the phrase prompt (G-B5).
- Each of these holds on its own.

## Alternatives rejected
- **A long-lived brain with a client per task.** It would keep warm HTTP connections and in-memory "again" across
  a Stop. Against it:
  - Each new client could only get a fresh stop line through the brain, over SCM_RIGHTS.
  - It needs a refactor of the brain's per-run `Link`, `StopSwitch`, `LiveState` and run-dir lock.

  Revisit after launch if benchmarks show tree spawning on the critical path. The warm tree hides start-up today.
- **The app as the client, in-process.** This breaks ADR 0030, which allows one Live period per process. A UI
  crash would also take the stop tap with it.
- **A separate run dir for app trees.** It creates two stop domains (see above).
- **Signals instead of the stop line.** The app would have to find the client's pid through the brain. Signals also
  carry no EOF lifeline.

## Residual risks
1. **A brain that outlives the lifeline.** If the brain holds the GIL in a C call, or is SIGSTOPped, when the app
   crashes, the reader thread's `os._exit` can't run. The brain then keeps the run-dir lock.
   - The next launch's trees get exit 7, which goes into the backoff with the fixed lines "Another handcuffs
     session is running" and "If this persists, end the old hc process in Activity Monitor".
   - The app never kills a process it didn't spawn.
   - That orphan tree's client already stopped and left on stop-line EOF. Availability is lost, never a stop
     domain.
2. **The pgid race.** Between a non-`ESRCH` probe and the signal, with the leader already reaped and the last
   member exiting, the pgid could in theory be reused. The app never reaps before the group is gone, so this window
   exists only after a leader crash, and it is microseconds wide.
3. **A setuid member.** A member that `exec`s a setuid binary would also answer `EPERM`, and would be read as gone.
   Nothing in the tree does this: the brain spawns only the absolute `hc-client` path.
4. **TCC responsibility.** We expect the client, a descendant of the app, to have its Accessibility and Input
   Monitoring use attributed to the app (the responsible process). Apple doesn't document this. Manual check M5
   (batch B) records it, and F103 builds on it. Batch B MB1 (2026-12-18) supports it for the microphone: tccd
   named `dev.handcuffs.app` as the subject of the client's request. So the app's signature must carry any
   hardened-runtime entitlement a TCC service requires (`audio-input`; ADR 0043 § 6).
5. **The dev brain's interpreter.**
   - `BrainLocator` refuses an interpreter if any ancestor directory is group- or world-writable.
   - On this Mac, the checkout's `.venv/bin/python` points at Homebrew's Python, under `/opt/homebrew/Cellar`,
     which is `drwxrwxr-x anaskhan admin`. So the dev app shows "The brain isn't installed where this build
     expects it".
   - The fix is to build the venv from a uv-managed Python (`~/.local/share/uv/python`, user-owned, 0755), or
     to wait for F159's bundled interpreter.
   - Loosening the rule (for example, allowing the admin group) is a decision for the human.

## API references
- Checked in the CLT 27.3 SDK headers on 2026-12-17:
  - sys/spawn.h: `POSIX_SPAWN_SETSID 0x0400`, `POSIX_SPAWN_CLOEXEC_DEFAULT 0x4000`.
  - spawn.h: `posix_spawn_file_actions_addinherit_np`.
  - sys/fcntl.h: `F_SETNOSIGPIPE 73`.
  - sys/socket.h: `SO_NOSIGPIPE 0x1022`.
  - NSApplication.h: `NSTerminateLater`, `replyToApplicationShouldTerminate:`.
  - NSStatusBar.h: `statusItemWithLength:`.
  - libproc.h: `proc_listpgrppids` (the alternative not chosen for group emptiness).
- Apple documentation:
  - NSStatusBar: https://developer.apple.com/documentation/appkit/nsstatusbar
  - Activation policy `.accessory`: https://developer.apple.com/documentation/appkit/nsapplication/activationpolicy-swift.enum/accessory
  - `applicationShouldTerminate(_:)`: https://developer.apple.com/documentation/appkit/nsapplicationdelegate/applicationshouldterminate(_:)
  - `makeProcessSource(identifier:eventMask:queue:)`: https://developer.apple.com/documentation/dispatch/dispatchsource/makeprocesssource(identifier:eventmask:queue:)
  - The posix_spawn(2), posix_spawnattr_setflags(3), killpg(2) and socketpair(2) man pages on macOS 27.2.
- Toolchain: CLT 27.3, Swift 6.4.4, no Xcode. Only the ObservationMacros and SwiftMacros plugins are installed. The
  UI is AppKit (`NSStatusItem` + `NSMenu`) with no macros. SwiftUI's `MenuBarExtra` is in the SDK, but it isn't
  needed and is harder to render deterministically in tests.
- No new dependencies.
