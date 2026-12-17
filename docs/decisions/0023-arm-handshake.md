# 0023 — Arm handshake: brain asks, client confirms, silence is refusal

**Status:** proposed (F136 contract, 2026-12-17)

**Context.** plan.md § 3 has `arm` / `disarm` going brain→client, but the code had them client→brain (brain
`CLIENT_TO_BRAIN`, Swift `Bridge.clientToBrain`), and there was no way for the client to say no (F035 contract,
launch risk R1). Live needs both sides to agree: the brain decides to arm (flag + typed phrase + its own
`TapWatch`), but only the client can see its stop tap, Secure Event Input, its stop latch and Accessibility
trust at that moment. Contract: docs/sprints/F136.md.

**Decision.**
- **Direction:** `arm` and `disarm` are B→C only; the client answers `arm` with a new C→B `arm_result`
  `{reply_to, status: armed|refused, reason}`, where `reason` is a closed enum (`stop_tap_unhealthy`,
  `secure_input`, `stopped`, `not_trusted`) and `null` iff armed. No free text crosses the wire; the brain prints
  its own fixed wording.
- **Fail closed:** the brain is armed only after a matching `arm_result{armed}` (same `reply_to`) arrives within
  1 s and its stop switch is still clear. Anything else (no reply, a late reply, a wrong `reply_to`, a send
  failure, a stop during the wait, a peer that didn't advertise `arm_result`) is refused. A refusal decided on the
  brain side after `arm` was sent is followed by a best-effort `disarm`, so a client that armed late disarms.
- **Allow-lists both ways:** wire directions (all 21 types) are kept apart from the post-handshake filters
  (the 18 non-handshake types). The brain's `send` refuses any type not in `BRAIN_SESSION` (it was a deny-list);
  the client's `send` uses `Bridge.clientToBrain`. Both are tested against plan.md § 3 and each other.
- **Versioning is lockstep:** brain and client ship together in one app, so the minor moves to 1 on both sides
  and each side requires an exact match in the handshake (brain `hello_err version_mismatch`, client
  `.versionMismatch`). There is no compatibility path for other minors. The exchange still checks that the
  peer's hello has `minor ≥ 1` and lists `arm_result` (defence in depth).
- **Scope:** F136 builds the wire change and the brain's `ArmExchange` (one place for the fail-closed rule);
  nothing calls it until F036, which owns the armed state on both sides.

**Alternatives rejected.**
- *No reply; the brain infers refusal from heartbeats* (ADR 0020's interim answer): the heartbeat can't carry the
  latch or Accessibility trust, and it lags by up to 500 ms, so the brain could believe it armed a client that
  refused. Kept only as a second signal (F035 still ends Live on tap loss).
- *Client-initiated arm:* the brain owns the session decision (flag, phrase, profile); a client asking to arm
  inverts that and was the inconsistency that caused R1.
- *Correlate by timing only (no `reply_to`):* a late answer to a timed-out `arm` could arm a later request.
