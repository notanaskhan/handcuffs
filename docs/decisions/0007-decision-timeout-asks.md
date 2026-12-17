# 0007 — A decision check that times out asks the user

**Status:** accepted (F046, 2026-12-17); the "awaited before the gate / the risk stage never awaits" bullet is superseded by ADR 0018 (F092). Everything else here still holds.

**Context.** Plan § 6 says the Phase 3 risk check calls a decision model with a 400 ms timeout and, on timeout, falls back to offline heuristics; only if both are unsure does it ask (`confirm_must`). The F046 test steps say a decider that sleeps past the timeout maps to "ask". These disagree. The heuristics can't read meaning the way a model can: an action the model would have called risky can pass them. If a timeout meant "heuristics only", a slow or overloaded model (or a hostile screen that makes the prompt slow) would quietly drop the model's judgement, which is the case the model is there for.

**Decision.**
- `decide.check_decision` maps a timeout to `ask`, like a malformed answer or an exception. Only exactly `no_risk`, `ask` or `deny` pass through. This is stricter than plan § 6 and follows the F046 test steps.
- The timeout is `asyncio.timeout(timeout_s)` around the decider, default 0.4 s, finite and > 0. A decider that swallows the cancellation still counts as timed out. The provider stream is closed on timeout and on cancel.
- The verdict reaches the gate only through `GateContext.decision` (exactly `Verdict | None`). The session awaits the check before the gate; the risk stage never awaits. It combines the verdict most-restrictive with its heuristics: `ask` adds `risk.model_ask` (`confirm_must`), `deny` adds `risk.model_deny` (`deny`), `no_risk` adds nothing. The model never lowers an outcome.
- Each `Verdict` carries the `action_id` it was asked about. A verdict for another action, or anything that isn't exactly a `Verdict`, is `risk.error` (`confirm_must`), so a stale verdict can't be reused.
- `None` (no decision call) gives exactly the F045 heuristic outcome.

**Consequences.**
- Speed: a slow model now costs a confirmation, not just latency. Worst case is 400 ms plus a confirm prompt. The brain may skip the decision call (leaving `decision=None`) in exactly two cases:
  - the verb is exempt (`hard_deny.EXEMPT`: say, ask, done, fail, wait);
  - the outcome is already `deny` (hard-deny, permission labels or scope), so nothing can raise it further.
  Every other action pays for the call, including ones the heuristics already mark `confirm_must`: a model `deny` still raises those to `deny`.
- Benchmarks (Phase 3) should report the decision span's `timeout` rate. A high rate means the model or its timeout is wrong for this machine; it is never a reason to make timeouts pass.
- The timing log gets a `decision` span with outcomes `no_risk`, `ask`, `deny`, `timeout`, `malformed` and `error`. Plan § 4.4's span list needs the planner to add `decision`.
- No new dependencies. `asyncio.timeout` is stdlib (Python 3.11+, https://docs.python.org/3/library/asyncio-task.html#asyncio.timeout).
