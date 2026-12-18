# 0018: Decision checks: four bounded questions, heuristic first, fail closed

**Status:** accepted (F092, 2026-12-17). Supersedes one bullet of ADR 0007 (see Decision, item 4).

## Context
Spec B-15 asks four bounded questions of a small fast model or offline heuristics:
- Is this addressed to me?
- Is the step done?
- Is this risky?
- Is the plan stale?

Each question has a timeout, and a malformed or late answer must fail closed. F046 built the risk question and its fail-closed core. ADR 0007 says a timeout means `ask`, and F046 awaited the risk check in the session, before the gate. F092 adds the other three questions and moves the live risk call into the gate itself, so every action path gets it without extra wiring.

## Decision
1. **Four templates, each with one closed answer set.** The answer is parsed strictly against the set of the template that asked: at most 32 characters, the whole trimmed text exactly one value, case-sensitive. An answer from another template (`yes` to the risk question) is malformed.

   | Question | Template | Answers | Fail-closed default |
   |---|---|---|---|
   | risky | `risk.v1` | `no_risk` / `ask` / `deny` | `ask`: `confirm_must` (`risk.model_ask`) |
   | addressed to me | `addressed.v1` | `yes` / `no` / `unsure` | `unsure`: not routed; ask the user |
   | step done | `step_done.v1` | `done` / `not_done` / `unsure` | `unsure`: not done; re-observe, never auto-retry |
   | plan stale | `plan_stale.v1` | `fresh` / `stale` / `unsure` | `stale`: drop the rest of the turn, re-plan |

   A model answer of `unsure` (and `ask` for risk) is always that template's default.

2. **Order: heuristic, then model, then default** (addressed, step done, plan stale).
   - The pure offline heuristic runs first. A sure answer is used, and **the model is never asked**. Speed comes first, and this is also the injection boundary: screen text can't talk the checker past a sure heuristic.
   - When the heuristic is unsure and a decisions model is routed, the model is asked with a 400 ms timeout. The timer is a race with an injected `sleep`, so tests run on a fake clock. A valid definite answer is used.
   - Otherwise the default applies: no route ("offline"), a timeout, a malformed answer, an error, or the model's own `unsure`.

3. **Risk keeps ADR 0007's fail-closed rules.**
   - The risk heuristic is the F045 stage, which already runs in the gate. It never says "sure, no risk" by itself, so with a route set the model is asked for every non-exempt action, and a failure is `ask`.
   - With no route, the gate gives exactly the F045 outcome (Q9: heuristics only by default). No span is written for this case, so timing logs stay as they were.

4. **The risk call is awaited inside the gate.** This supersedes ADR 0007's bullet "the session awaits the check before the gate; the risk stage never awaits".
   - A new stage, `risk_model`, sits right after the sync `RiskStage` and before the name floor. It awaits `GateContext.checks.risky(...)` under the gate's per-stage limit (1.0 s). `DecisionChecks` refuses a timeout where `timeout_s + ABANDON_S` is not under that limit.
   - `GateContext.checks` is set once, in `Session.__init__`, so the F048 rule holds: the context is pre-built and never replaced per action.
   - The F046 `GateContext.decision` seam stays, and stays `None` in production.
   - The verdict combines most-restrictive, so a model can only raise an outcome.
   - Safety still imports no provider code. It uses only the decide interface (`checks`, `from_action`, `question`, `verdict`), and a guardrail and a subprocess `sys.modules` test pin this.

5. **No call after an earlier deny.**
   - A stage whose `skip_after_deny` reads exactly `True` is not run once an earlier stage denied. Only `risk_model` sets the flag.
   - DENY is the strictest outcome, so skipping never changes an outcome. It only saves the call (ADR 0007's skip rule, now implemented).
   - Exempt verbs (say, ask, done, fail, wait) never call.
   - An app outside the session's scope, or outside Private mode's one app, is `ask` without a call, so nothing about it leaves the Mac.

6. **One helper reads the Action.** `decide.from_action.action_facts` is the only decide code that reads an Action's args. It keeps:
   - the ids, the app and the verb;
   - the classifier's intent (never `Action.intent`);
   - the resolver's label (plus `near` only for an unnamed control, and never the element's value);
   - a capped summary: typed text up to 120 characters, or `[secure field]` for a secure target.

   All untrusted text is kept on one line, capped and fenced with the session tag. Prompts never include personality: the addressed question takes a name string, never a profile. Planner and decision prompts don't import each other and share no sentence.

7. **Telemetry.**
   - Span names: `decision` (risk), `decision_addressed`, `decision_step_done`, `decision_plan_stale`.
   - Each span holds ids, the app's bundle id, `ms` and an outcome. The outcome is the model's answer, or `timeout`, `malformed`, `error`, `heuristic` (sure, no call) or `offline`.
   - No question, answer text, label, value, utterance or name is ever logged.

8. **Stop.**
   - A stop that cancels the tracked turn cancels the check: CancelledError propagates, the stream is closed, and there is no decision and no ticket.
   - A halt alone lets the check end (at most 0.45 s). The dispatcher's post-decide stop check then refuses with `deny.stopped`.

## Consequences
- **What leaves the Mac.** With a cloud or custom-host decisions route, each non-exempt action sends that host:
  - the verb and intent class;
  - the app's name and bundle id;
  - the target's label, and its `near` text when the control's label doesn't name it;
  - what the action does, from its args: up to 120 characters of typed text, the key combo, the menu item (`pick`), the scroll direction, or the app to launch.

  It never sends secure-field text, typed text for a target the resolver can't confirm (that is `ask` with no call), or element values. This happens in Rehearsal too. The S-14 start-up disclosure lists exactly these fields in a second sentence, shown only when the decisions host leaves the Mac.
- **The view can't change under the await.** The gate reads the shown view (table gen, the action's target, the focused element) before the stages and again after every awaited stage. If it changed, the action is denied with `gate.view_changed`, so no verdict is applied to a view it wasn't about.
- **Later checks.** `step_done` sends readback values and window titles, and `addressed` sends the utterance and agents' names. Neither may go to a cloud route until this ADR and the disclosure are extended for them.
  - *2026-12-18 (F061, ADR 0047):* `step_done` as wired is narrower: risk.v1's fields plus the target's `selected` flag before and after, no values or titles, and the model is asked only for non-exempt actions (never a secure target, Private mode, `put` or `keys`).
- **Speed.** With a routed model, each non-exempt action can take up to 400 ms longer, and a slow model costs a confirmation (ADR 0007). With the default (no decisions route) the cost is zero. F089's `hc check` warns when the decisions model is slower than 0.4 s. A parallel start of the risk call alongside earlier stages is deferred to F066.
- **Consumers.** Addressed (F096), step done (F061/F067/F068) and plan stale (F066/F067) ship as tested checks. Their callers apply the defaults above. A model `done` is "judged done", never "verified".
- **No new dependencies.** `asyncio` is stdlib (Python 3.14; https://docs.python.org/3/library/asyncio-task.html).
