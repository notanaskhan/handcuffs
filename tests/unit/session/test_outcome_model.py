"""F061 T1-T4, T27-T28 (docs/sprints/F061.md § 1 D1, Rev 2 § 11.1, 11.2, 11.5, 11.13): the pure outcome model.

`classify` turns one act result into kind / cause / effect; `effect` is what F067's retry policy reads. The
expected table here is computed from the wire schema's own rules, never from `classify`.
"""

import json
import re
from itertools import product
from pathlib import Path

import pytest

from hc.core.action import Verb
from hc.session.outcome import (
    FAILURE_REASONS,
    REFUSAL_REASONS,
    Cause,
    Effect,
    Kind,
    StepOutcome,
    classify,
    failure_note,
)

ROOT = Path(__file__).resolve().parents[3]
DEFS = json.loads((ROOT / "protocol/schema/defs.schema.json").read_text(encoding="utf-8"))["$defs"]
SCHEMA_FAILURE = frozenset(DEFS["failure_reason"]["enum"])
SCHEMA_REFUSAL = frozenset(DEFS["refusal_reason"]["enum"])
STATUSES = DEFS["act_result"]["properties"]["status"]["enum"]
INPUT = (Verb.TAP, Verb.PUT, Verb.KEYS, Verb.SCROLL, Verb.PICK, Verb.LAUNCH)
U, MAYBE, NONE, CHANGED = Kind.UNVERIFIABLE, Effect.MAYBE, Effect.NONE, Effect.CHANGED


def test_the_reason_sets_are_the_schemas() -> None:
    assert frozenset(FAILURE_REASONS) == SCHEMA_FAILURE
    assert frozenset(REFUSAL_REASONS) == SCHEMA_REFUSAL
    assert sorted(STATUSES) == sorted(k.value for k in Kind)


# --- T1: the D1 table, row by row --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("verb", "status", "reason", "act_us", "bound", "want"),
    [
        (Verb.TAP, "verified", None, 1200, False, (U, Cause.UNBOUND, MAYBE)),
        (Verb.TAP, "no_answer", None, None, True, (U, Cause.NO_ANSWER, MAYBE)),
        (Verb.TAP, "deny.stopped", None, None, True, (U, Cause.STOPPED, MAYBE)),
        (Verb.TAP, "maybe", None, 1, True, (U, Cause.UNKNOWN_REASON, MAYBE)),
        (Verb.TAP, "verified", None, None, True, (U, Cause.INCONSISTENT, MAYBE)),
        (Verb.KEYS, "verified", None, 50, True, (U, Cause.NO_READBACK, MAYBE)),
        (Verb.TAP, "verified", None, 50, True, (Kind.VERIFIED, None, CHANGED)),
        (Verb.LAUNCH, "verified", None, 0, True, (Kind.VERIFIED, None, CHANGED)),  # already running (§ 11.13)
        (Verb.TAP, "unverifiable", None, 50, True, (U, None, MAYBE)),
        (Verb.TAP, "refused", "stale", None, True, (Kind.REFUSED, Cause.STALE, NONE)),
        (Verb.KEYS, "refused", "stopped", None, True, (Kind.REFUSED, Cause.STOPPED, MAYBE)),  # § 11.1
        (Verb.TAP, "refused", "not_armed", 7, True, (Kind.REFUSED, Cause.NOT_ARMED, MAYBE)),  # defensive
        (Verb.PUT, "failed", "ax_error", None, True, (Kind.FAILED, Cause.AX_ERROR, NONE)),
        (Verb.PUT, "failed", "stale", 900, True, (Kind.FAILED, Cause.STALE, NONE)),
        (Verb.PUT, "failed", "unsupported", 900, True, (Kind.FAILED, Cause.UNSUPPORTED, NONE)),
        (Verb.PUT, "failed", "no_effect", 1200, True, (Kind.FAILED, Cause.NO_EFFECT, MAYBE)),  # lying set
        (Verb.PUT, "failed", "mismatch", 1200, True, (Kind.FAILED, Cause.MISMATCH, MAYBE)),
        (Verb.KEYS, "failed", "ax_error", 30, True, (Kind.FAILED, Cause.AX_ERROR, MAYBE)),
    ],
)
def test_d1_rows(verb: Verb, status: str, reason: str | None, act_us: int | None, bound: bool,
                 want: tuple[Kind, Cause | None, Effect]) -> None:  # fmt: skip
    got = classify(verb, status, reason, act_us, bound=bound)
    assert (got.kind, got.cause, got.effect) == want


# --- T2: exhaustive over the schema, with the pair rules (Rev 2 § 11.2) -----------------------------------


def expected(verb: Verb, status: str, reason: str | None, act_us: int | None) -> tuple[Kind, Effect]:
    """The schema's if/then rules: verified/unverifiable carry no reason; failed carries a failure reason,
    refused a refusal reason. Anything else is unknown_reason (fail closed)."""
    if status in ("verified", "unverifiable") and reason is not None:
        return U, MAYBE
    if status == "failed" and reason not in SCHEMA_FAILURE:
        return U, MAYBE
    if status == "refused" and reason not in SCHEMA_REFUSAL:
        return U, MAYBE
    if status == "verified":
        return (Kind.VERIFIED, CHANGED) if act_us is not None and verb is not Verb.KEYS else (U, MAYBE)
    if status == "unverifiable":
        return U, MAYBE
    if status == "refused":
        return Kind.REFUSED, (MAYBE if verb is Verb.KEYS or act_us is not None else NONE)
    no_change = act_us is None or reason in ("stale", "unsupported")
    return Kind.FAILED, (NONE if no_change else MAYBE)


REASONS = [*sorted(SCHEMA_FAILURE | SCHEMA_REFUSAL), None, "zz_unknown"]


@pytest.mark.parametrize(("status", "reason"), list(product(STATUSES, REASONS)))
def test_every_status_reason_pair(status: str, reason: str | None) -> None:
    for verb, act_us in product(INPUT, (None, 1200)):
        got = classify(verb, status, reason, act_us, bound=True)
        assert (got.kind, got.effect) == expected(verb, status, reason, act_us), (verb, act_us)
        if got.kind is Kind.VERIFIED:
            assert status == "verified" and act_us is not None and verb is not Verb.KEYS
        if (got.kind, got.effect) == (U, MAYBE) and (status, reason) != ("unverifiable", None):
            assert got.cause in (Cause.UNKNOWN_REASON, Cause.INCONSISTENT, Cause.NO_READBACK)


@pytest.mark.parametrize(
    ("status", "reason"),
    [("verified", "stale"), ("unverifiable", "no_effect"), ("failed", None), ("refused", None),
     ("failed", "not_armed"), ("refused", "no_effect"), ("refused", "mismatch"), ("failed", "zz_unknown")],
)  # fmt: skip
def test_bad_pairs_are_unknown_reason(status: str, reason: str | None) -> None:
    got = classify(Verb.TAP, status, reason, 1200, bound=True)
    assert (got.kind, got.cause, got.effect) == (U, Cause.UNKNOWN_REASON, MAYBE)


def test_stale_is_valid_with_both_statuses() -> None:
    assert classify(Verb.TAP, "refused", "stale", None, bound=True).kind is Kind.REFUSED
    assert classify(Verb.PUT, "failed", "stale", 5, bound=True).kind is Kind.FAILED


# --- T3: ADR 0041's lists for retry owners -----------------------------------------------------------------


def test_adr_0041_guarantee_no_change() -> None:
    cases = [("refused", r, None) for r in sorted(SCHEMA_REFUSAL)] + [
        ("failed", "unsupported", None), ("failed", "stale", None), ("failed", "no_effect", None),
        ("failed", "ax_error", None), ("failed", "timeout", None)]  # fmt: skip
    for status, reason, act_us in cases:
        assert classify(Verb.PUT, status, reason, act_us, bound=True).effect is NONE, (status, reason)


def test_adr_0041_may_have_changed() -> None:
    cases = [("verified", None), ("unverifiable", None), ("failed", "mismatch"), ("failed", "no_effect"),
             ("failed", "ax_error")]  # fmt: skip
    for status, reason in cases:
        assert classify(Verb.PUT, status, reason, 1200, bound=True).effect in (MAYBE, CHANGED), status


def test_keys_refused_may_have_acted() -> None:
    for reason in sorted(SCHEMA_REFUSAL):
        assert classify(Verb.KEYS, "refused", reason, None, bound=True).effect is MAYBE


# --- T4 ----------------------------------------------------------------------------------------------------


def test_keys_verified_is_no_readback_and_launch_verified_is_checked() -> None:
    keys = classify(Verb.KEYS, "verified", None, 40, bound=True)
    assert (keys.kind, keys.cause, keys.effect) == (U, Cause.NO_READBACK, MAYBE)
    launch = classify(Verb.LAUNCH, "verified", None, 0, bound=True)
    assert (launch.kind, launch.effect) == (Kind.VERIFIED, CHANGED)


def test_step_outcome_validates_its_types() -> None:
    with pytest.raises(TypeError):
        StepOutcome("failed", Cause.NO_EFFECT, MAYBE)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        StepOutcome(Kind.FAILED, "no_effect", MAYBE)  # type: ignore[arg-type]


# --- T27, T28: the failure note (Rev 2 § 11.5) -------------------------------------------------------------

GOLDEN = ("Your previous plan stopped at its step 2: the step was failed (no_effect); the app may have "
          "changed. 1 step(s) of this task are done so far; 1 failed in a row in this app. Look at the "
          "screen below before planning what is left.")  # fmt: skip
ALLOW = re.compile(
    r"^Your previous plan stopped at its step \d+: the step was (verified|failed|unverifiable|refused) "
    r"\([a-z_]+\); the app (did not change|may have changed|changed)\. \d+ step\(s\) of this task are done "
    r"so far; \d+ failed in a row in this app\. Look at the screen below before planning what is left\.$"
)


def test_failure_note_golden() -> None:
    outcome = StepOutcome(Kind.FAILED, Cause.NO_EFFECT, MAYBE)
    assert failure_note(2, outcome, done=1, consecutive=1) == GOLDEN


@pytest.mark.parametrize(
    ("step", "outcome", "done", "consecutive"),
    [
        (1, "raw-str-cause", 0, 0),  # a plain str cause (built unvalidated below)
        (True, StepOutcome(Kind.FAILED, Cause.NO_EFFECT, MAYBE), 0, 0),
        (0, StepOutcome(Kind.FAILED, Cause.NO_EFFECT, MAYBE), 0, 0),
        (1, StepOutcome(Kind.FAILED, Cause.NO_EFFECT, MAYBE), -1, 0),
        (1, StepOutcome(Kind.FAILED, Cause.NO_EFFECT, MAYBE), 0, -1),
        (1, "failed", 0, 0),
    ],
)
def test_failure_note_refuses_anything_but_ints_and_enums(step: object, outcome: object, done: object,
                                                          consecutive: object) -> None:  # fmt: skip
    if outcome == "raw-str-cause":
        outcome = unvalidated(Kind.FAILED, "no_effect", MAYBE)
    with pytest.raises((ValueError, TypeError)):
        failure_note(step, outcome, done=done, consecutive=consecutive)  # type: ignore[arg-type]


def unvalidated(kind: object, cause: object, effect: object) -> StepOutcome:
    """A StepOutcome that skipped its own checks (mutant M30: failure_note must check again)."""
    raw = object.__new__(StepOutcome)
    for name, value in (("kind", kind), ("cause", cause), ("effect", effect)):
        object.__setattr__(raw, name, value)
    return raw


def test_failure_note_allow_list() -> None:
    seen = set()
    for status, reason, verb, act_us in product([*STATUSES, "no_answer", "deny.stopped"], REASONS, INPUT,
                                                (None, 1200)):  # fmt: skip
        for bound in (True, False):
            outcome = classify(verb, status, reason, act_us, bound=bound)
            seen.add(outcome)
    assert len(seen) > 10
    for outcome in seen:
        for step, done, consecutive in product((1, 3, 40), (0, 2), (0, 5)):
            assert ALLOW.match(failure_note(step, outcome, done=done, consecutive=consecutive)), outcome
