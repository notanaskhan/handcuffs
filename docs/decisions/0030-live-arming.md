# 0030 — Live arming: a typed phrase at a terminal, one Live period per client process

**Status:** proposed (F036, 2026-12-17). Contract: docs/sprints/F036.md (Rev 2). Builds on ADR 0020 (stop tap
health) and ADR 0023 (arm handshake).

**Context.** Spec US-6 / S-6: Rehearsal is the default; Live needs `--live` plus an explicit confirmation, per
session, and ends on stop, quit or crash. F136 built the handshake (`arm` → `arm_result`, fail closed); F035
built tap health. Nothing decided what "explicit confirmation" is, or whether a client may arm twice.

**Decision.**
- **The phrase.** `hc run --live` asks once, after every start refusal and before anything is spawned, on
  stderr: type `go live` (surrounding whitespace ignored, case-insensitive, exact otherwise; at most 64 bytes;
  the line must end with Enter). stdin **and** stderr must both be terminals, so a pipe (`echo go live | hc …`)
  or a hidden prompt never arms. Type-ahead is discarded with `tcflush(TCIFLUSH)` right before the prompt, so
  only an answer typed after it counts. hc never re-prints, logs or records the typed line. Anything else
  (wrong line, EOF, no terminal) prints one fixed line and the run continues in Rehearsal; Ctrl-C exits 130 with
  nothing spawned. Exit 13 ("--live refused") is retired.
- **Then the handshake.** After the client's hello: the brain's stop switch, the brain's tap mirror
  (`TapWatch.refusal()`), `ArmExchange.request` (1 s, fail closed), a stop re-check, `LiveState.begin`, and an
  immediate `TapWatch.check()`. The client answers `arm` after its latch, its own state, Accessibility trust
  and `StopTapMonitor.armRefusal()`, then re-polls the tap and re-reads the latch after arming. Every refusal
  prints a fixed brain line; no client text is ever shown. The header says Live only after the client's `armed`.
- **Live changes the gate's mode, nothing else.** `Mode.LIVE` is produced only in `Session.begin_turn`, from the
  run's LiveState; labels stay `CLI_RUN_PROFILE` (Sends and Spends off). The dispatcher re-reads the armed state
  per action. F036 still sends no `act` (F049, after F179's pre-act hardening).
- **One Live period per client process (and per run).** The client's `LiveArming` goes `idle → armed → ended`
  and never back: a second `arm`, or an `arm` after a `disarm`, is refused (`unavailable`; `stopped` once the
  latch is set). Nothing resets the stop latch, replaces the held ledger or re-arms. `hc run` spawns a new
  client per run, so a new session is how Live is re-armed. This removes the re-arm obligations (F035 e, F052
  Rev 5, F032) instead of half-solving them; a guardrail names them for whoever adds a long-lived client (the
  menu-bar app, F101/F120), which needs an amendment to this ADR.
- **Disarm is guaranteed.** Brain: a stop hook (every source) ends a pending arm wait at once and sends
  `disarm{stop}`; a normal end sends `disarm{quit}`, a failure `disarm{error}`; an arm timeout, a failed send or
  any error after `arm` also owes `disarm{error}`; the Link drains these (bounded, 0.1 s each) before it closes
  the session. Client: every `SessionGuard` stop ends Live first (all nine stop reasons, peer loss included);
  a `disarm` ends Live and releases the ledger (sealed) without the latch; a release that leaves anything held is
  retried once 50 ms later. Crash or SIGKILL: armed state is in memory only; the held-input file replay
  (ADR 0011) releases at the next start.
- **The client's Live read is lock-free** (`Synchronization.Atomic<UInt8>`, macOS 15+, our floor is 26;
  https://developer.apple.com/documentation/synchronization/atomic, checked 2026-12-17), so the tap's health
  poll can read it under its own lock (F035 security fix).

**Residual risk (stated, accepted).** An automation tool that drives a pseudo-terminal (expect, `script`, a
terminal emulator's scripting) can type the phrase: the phrase proves a terminal is attached, not that a human
typed it. That needs local code execution as the user, which already beats every other control. A
prompt-injected planner has no path to stdin: it runs only after the prompt was answered, and its output is
command lines that go through the gate, never to the terminal's input.

**Alternatives rejected.**
- *A random per-session code to type back:* more friction on every Live run for no gain against the pty case
  above; the fixed phrase plus TTY rule and type-ahead flush already stops pipes and stray keystrokes.
- *Re-arming within one client process now:* needs latch reset, fresh tap/guard state, a fresh bring-forward
  engine and ledger replacement, all for a CLI that never re-arms. Deferred to the menu-bar app.
- *`y`/`yes` confirmation:* too easy to type by habit at a terminal full of prompts.
