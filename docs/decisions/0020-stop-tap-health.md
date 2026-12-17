# 0020 — Stop tap health: when the stop gesture counts as working, and what Live does when it doesn't

**Status:** proposed (F035, 2026-12-17). Contract: docs/sprints/F035.md.

**Context.** Spec S-7: "The client refuses to go Live if the stop gesture cannot be installed (e.g. Input
Monitoring denied)." Plan § 5.3: the tap is re-enabled on `tapDisabledByTimeout`; if it can't be created or
stays disabled, Live is refused or ended. F031 built the tap (`HCStop.StopController`, listen-only session tap,
health check), but nothing builds it in the real client yet, so today the gesture does nothing and the
heartbeat says `tap: absent`.

What Apple documents (checked 2026-12-17, macOS 26 SDK headers in CLT 27.3 and developer.apple.com):
- `CGEvent.tapCreate` returns `NULL` "if the event tap could not be created". Key up/down events reach a
  session tap only for root or a process with assistive-device access; without permission "the appropriate
  bits in the mask are cleared. If that results in an empty mask, this function returns NULL" (our mask is
  key-down only, so no permission means no tap).
  https://developer.apple.com/documentation/coregraphics/cgevent/tapcreate(tap:place:options:eventsofinterest:callback:userinfo:)
- Listen access (System Settings > Privacy & Security > Input Monitoring) is checked with
  `CGPreflightListenEventAccess()`, which never prompts.
  https://developer.apple.com/documentation/coregraphics/cgpreflightlisteneventaccess()
- `kCGEventTapDisabledByTimeout` / `kCGEventTapDisabledByUserInput` are "out of band event types … delivered to
  the event tap callback to notify it of unusual conditions that disable the event tap" (CGEventTypes.h).
  "If an event tap becomes unresponsive, or if a user requests that event taps be disabled, then a
  `kCGEventTapDisabled` event is passed to the event tap callback function. Event taps may be re-enabled by
  calling this function" (`CGEvent.tapEnable`).
  https://developer.apple.com/documentation/coregraphics/cgeventtype/tapdisabledbytimeout
  https://developer.apple.com/documentation/coregraphics/cgeventtype/tapdisabledbyuserinput
  https://developer.apple.com/documentation/coregraphics/cgevent/tapenable(tap:enable:)
  https://developer.apple.com/documentation/coregraphics/cgevent/tapisenabled(tap:)
- While any app has Secure Event Input on (a password field, Terminal's Secure Keyboard Entry) a session tap
  gets no key events; `IsSecureEventInputEnabled()` (Carbon HIToolbox) reports it.
  https://developer.apple.com/library/archive/technotes/tn2150/_index.html

**Decision.**
- **The client decides tap health; the brain mirrors it.** Three states, the existing v1 `TapState`:
  `ok` (tap created, enabled, its run-loop thread alive, and Secure Event Input off), `unhealthy` (tap exists
  but is disabled and the re-enable didn't take, or its thread died, or Secure Event Input is on), `absent`
  (never created: no listen access, `tapCreate` returned NULL, the thread didn't attach, or the test off
  switch). Listen access revoked mid-session (Input Monitoring turned off) is `unhealthy` too: every poll
  calls `CGPreflightListenEventAccess()`, which only checks ("Checks whether the current process already has
  event listening access", CGEvent.h) and never prompts (prompting is `CGRequestListenEventAccess`, "potentially
  prompting"); Apple documents no cost for it, and it runs at most every 500 ms plus once a second (security
  review MEDIUM). Health is polled (`StopController.checkHealth()` plus the secure-input check), never inferred from
  `start()` having returned.
- **No wire change.** The client reports through what v1 already has: `hello.capabilities` contains
  `stop_tap` iff the state is `ok` when the hello is built, and every client heartbeat (every 500 ms) carries
  the current `tap`. The brain treats a `null` tap as `unhealthy`. A lost tap during Live is told with the
  existing `stop{source: permission_lost}`. No new type, field or minor bump.
- **Bounded retries, then fail closed.**
  - Creation: up to 3 attempts, 100 ms apart, before the hello (at most ~200 ms added to client start). Then
    `absent` for the whole process. Granting Input Monitoring takes effect at the next session (a new run
    spawns a new client). We never call `CGRequestListenEventAccess` (it prompts); the refusal text says
    where to grant it.
  - Re-enable: on every disabled notice (timeout or user input) the tap is re-enabled at once (RealTapBackend
    in the callback, then StopController). If it still reads disabled, each health poll tries one more
    re-enable, at most 3 consecutive failed polls; after that the tap is `unhealthy` for the rest of the
    process with no more attempts. A re-enable that takes resets the count.
- **Refuse Live; end Live.** Arming needs `ok` on both sides: the brain checks its mirrored state before
  arming (F036 calls `TapWatch.refusal()`), and the client re-checks when it receives `arm` (F036 calls
  `StopTapMonitor.armRefusal()`). While Live, any state other than `ok` ends it on both sides: the client
  stops itself through `SessionGuard.stop(.tapLost)` (latch, release held keys, AX flags, wire `stop`
  `permission_lost`), and the brain, on a heartbeat that isn't `ok`, runs `StopSwitch.stop("permission_lost")`.
  Either one alone is enough. Rehearsal ignores tap health: it posts nothing, so it works without a tap.
- **Secure Event Input counts as unhealthy**, including during Live. Cost: a Live session ends if the user
  focuses a password field or turns on Secure Keyboard Entry anywhere. Accepted: the gesture really is blind
  then, the menu-bar Stop doesn't exist until Phase 4, and Ctrl-C only works if the terminal is frontmost.
  Revisit when the menu-bar Stop ships (it can't be blinded). A Secure Input loss during Live goes out as
  the same `stop{source: permission_lost}` as any other tap loss; there is no separate wire source.
- **The gesture takes the session-end path.** A double-Esc stop goes through `SessionGuard` (latch → release
  → line → wire `stop{gesture}` → AX flag release) instead of a separate release on StopController's queue
  only, so held keys and Electron flags are released at once on a gesture (F065 note).
- **Test off switch** `HC_STOP_TAP=off` makes the tap `absent` (never created). It can only make the client
  stricter (Live refused), the brain never passes it (`CLIENT_ENV_KEEP`), and the one real-process test uses
  it so no test ever creates a real tap.

**Alternatives rejected.**
- A new `tap_status` / `arm_refused` message: needs a minor bump and capability negotiation for something the
  heartbeat already carries every 500 ms.
- Retrying creation for the whole session: TCC changes for listen access apply to new processes; a loop
  would only add load. A new run retries.
- Ending Live only after N unhealthy heartbeats: the gesture is blind for that whole window.
- Letting Live continue under Secure Event Input with a warning: the user's one documented stop wouldn't work.
