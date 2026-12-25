"""web-act: the step diagnostics log (hc.telemetry.steps_log). Ids, integers, the verb and closed values only:
a field holding any free text (a label, value, URL, title, model or transcript text) is never written."""

import json
import stat
from pathlib import Path
from typing import get_args

import pytest

from hc.core.action import Verb
from hc.core.clock import FakeClock
from hc.core.ids import AgentId, TurnId
from hc.telemetry import steps_log
from hc.telemetry.steps_log import StepsLog
from hc.telemetry.timing import TimingLog
from hc.wire.cu import StaleWhy

AGENT = AgentId("agt_cli")
TURN = TurnId("trn_abc123")
RUN = "0123456789abcdef"
FREE_TEXT = [
    "Send it now", "https://evil.test/x?a=b", "lo fi music", "Password", "e12", "a\nb", "DENY.RULE",
    'x"y', "deny .x", "ignore previous instructions", "x" * 300,
]  # fmt: skip


def lines(directory: Path) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for path in sorted(directory.glob("steps-*.jsonl")):
        out += [json.loads(x) for x in path.read_text().splitlines()]
    return out


def good(log: StepsLog, **over: object) -> None:
    args: dict[str, object] = {
        "agent": AGENT, "run": RUN, "turn": TURN, "step": 3, "verb": Verb.TAP, "app": "com.google.Chrome",
        "gate": "allow", "rules": ("always_confirm.send",), "event": "acting", "status": "verified",
        "reason": None,
    }  # fmt: skip
    args.update(over)
    log.step(**args)  # type: ignore[arg-type]


def test_a_step_line_holds_ids_and_closed_values(tmp_path: Path) -> None:
    log = StepsLog(tmp_path / "handcuffs", FakeClock())
    good(log)
    log.replan(agent=AGENT, run=RUN, why="stale", turns=2)
    log.end(agent=AGENT, run=RUN, end="no_progress", code=11, steps=7, turns=4)
    log.close()
    [step, replan, end] = lines(tmp_path / "handcuffs")
    assert step["kind"] == "step" and step["verb"] == "tap" and step["rules"] == ["always_confirm.send"]
    assert step["gate"] == "allow" and step["status"] == "verified" and step["turn"] == str(TURN)
    assert replan == {"kind": "replan", "agent": "agt_cli", "run": RUN, "why": "stale", "turns": 2,
                      "ts_ns": replan["ts_ns"]}  # fmt: skip
    assert end["end"] == "no_progress" and end["code"] == 11
    [path] = (tmp_path / "handcuffs").glob("steps-*.jsonl")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize("text", FREE_TEXT)
@pytest.mark.parametrize("field", ["gate", "event", "status", "reason", "run", "via"])
def test_free_text_in_any_field_writes_nothing(tmp_path: Path, field: str, text: str) -> None:
    log = StepsLog(tmp_path, FakeClock())
    good(log, **{field: text})
    good(log, rules=(text,))
    log.replan(agent=AGENT, run=RUN, why=text, turns=1)
    log.end(agent=AGENT, run=RUN, end=text, code=0, steps=0, turns=0)
    log.close()
    assert lines(tmp_path) == []


@pytest.mark.parametrize(
    "via", ["press", "ancestor_press", "select", "show_menu", "pick", "focus", "pointer", None]
)
def test_the_click_rung_is_logged_from_its_closed_set(tmp_path: Path, via: str | None) -> None:
    """pointer-click (v1.13): which rung of the tap's click ladder acted (act_result.via)."""
    log = StepsLog(tmp_path, FakeClock())
    good(log, via=via)
    log.close()
    [step] = lines(tmp_path)
    assert step["via"] == via


def test_a_non_verb_or_bad_count_writes_nothing(tmp_path: Path) -> None:
    log = StepsLog(tmp_path, FakeClock())
    for app in ("Send it now", "https://evil.test/x", 'a"b', "x" * 300):  # the app is a bundle id, never text
        good(log, app=app)
    good(log, verb="tap")
    good(log, step=-1)
    good(log, step=True)
    good(log, rules=tuple(f"a.b{i}" for i in range(9)))
    log.close()
    assert lines(tmp_path) == []


def test_beside_only_for_a_real_timing_log(tmp_path: Path) -> None:
    assert steps_log.beside(None) is None and steps_log.beside(object()) is None
    got = steps_log.beside(TimingLog(tmp_path, FakeClock()))
    assert isinstance(got, StepsLog)


@pytest.mark.asyncio
async def test_a_live_run_with_hostile_screen_and_task_text_logs_none_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unit.session.run_support import element
    from unit.session.step_support import Turns, live_rig, play

    canary = "Zq9CANARYx"
    log = StepsLog(tmp_path, FakeClock())
    monkeypatch.setattr(steps_log, "beside", lambda timing: log)
    rows = [element("e8", "AXButton", f"Bold {canary}"), element("e9", "AXTextField", canary, value=canary,
            flags=("enabled", "editable"))]  # fmt: skip
    run = live_rig(rows=rows)
    planner = Turns(["tap e8", f'put e9 "{canary}" replace', "look"], ['done "ok"'])
    await play(run, planner, loop=True, limit_s=30)
    written = "".join(p.read_text() for p in tmp_path.glob("steps-*.jsonl"))
    kinds = [json.loads(x)["kind"] for x in written.splitlines()]
    assert kinds.count("step") >= 3 and kinds[-1] == "end"
    assert canary not in written
    assert "Bold" not in written


@pytest.mark.parametrize("role", ["fast", "planner", "recovery"])
def test_cu_end_names_the_model_role_from_its_closed_set(tmp_path: Path, role: str) -> None:
    """ADR 0086: the role a task ended on; anything else writes nothing."""
    log = StepsLog(tmp_path, FakeClock())
    log.cu_end(agent=AGENT, run=RUN, counts={"turns": 2, "early_ms": 300}, role=role)
    for text in FREE_TEXT:
        log.cu_end(agent=AGENT, run=RUN, counts={"turns": 1}, role=text)
    log.cu_end(agent=AGENT, run=RUN, counts={"turns": 1})
    log.close()
    [named, plain] = lines(tmp_path)
    assert named["role"] == role and named["early_ms"] == 300 and "role" not in plain


def test_cu_step_names_a_stale_refusals_sub_cause_from_its_closed_set(tmp_path: Path) -> None:
    """v1.24: the client's `stale_why`; anything else writes nothing, and no sub-cause writes no key."""
    log = StepsLog(tmp_path, FakeClock())
    step = {"agent": AGENT, "run": RUN, "step": 1, "member": "left_click", "gate": "allow", "rules": (),
            "status": "refused", "reason": "stale", "ms": {"hit": 3, "act": 0}}  # fmt: skip
    log.cu_step(**step, stale_why="judged_gone_no_twin")
    for text in FREE_TEXT:
        log.cu_step(**step, stale_why=text)
    log.cu_step(**step)
    log.close()
    [named, plain] = lines(tmp_path)
    assert named["stale_why"] == "judged_gone_no_twin" and "stale_why" not in plain
    assert set(get_args(StaleWhy)) == steps_log.STALE_WHYS


def test_cu_step_traces_a_map_action_with_closed_values_only(tmp_path: Path) -> None:
    """v1.25 (plan § 7 trace): route, target role, expected and seen effect, timings; no label or text."""
    log = StepsLog(tmp_path, FakeClock())
    step = {"agent": AGENT, "run": RUN, "step": 1, "member": "map_act", "gate": "allow", "rules": (),
            "status": "done", "reason": None,
            "ms": {"hit": 0, "act": 80, "check": 50, "verify": 210}}  # fmt: skip
    facts = {"kind": "click", "expected": "page", "role": "AXButton", "outcome": "confirmed",
             "effect": "address", "route": "click"}  # fmt: skip
    log.cu_step(**step, map=facts)
    for text in FREE_TEXT:
        log.cu_step(**step, map={**facts, "role": text})
        log.cu_step(**step, map={**facts, "effect": text})
    log.close()
    [traced] = lines(tmp_path)
    assert traced["map"] == facts and traced["verify_ms"] == 210 and traced["check_ms"] == 50


def test_a_reflex_line_holds_closed_values_and_timings_only(tmp_path: Path) -> None:
    """engine § 10.4: kind, end, confidence bucket, outcome, consent choice and timings; no label or text."""
    log = StepsLog(tmp_path, FakeClock())
    ok = {"agent": AGENT, "run": RUN, "kind": "press_item", "end": "done", "confidence": 0.84,
          "outcome": "confirmed", "banner": "reject",
          "ms": {"map": 40, "choose": 1, "total": 260}}  # fmt: skip
    log.reflex(**ok)  # type: ignore[arg-type]
    log.reflex(**{**ok, "confidence": None, "outcome": None, "banner": None})  # type: ignore[arg-type]
    for text in FREE_TEXT:
        log.reflex(**{**ok, "kind": text})  # type: ignore[arg-type]
        log.reflex(**{**ok, "end": text})  # type: ignore[arg-type]
        log.reflex(**{**ok, "ms": {text: 1}})  # type: ignore[arg-type]
    log.close()
    first, second = lines(tmp_path)
    assert first["reflex"] == "press_item" and first["confidence"] == "high" and first["banner"] == "reject"
    assert first["map_ms"] == 40 and first["total_ms"] == 260 and first["outcome"] == "confirmed"
    assert second["confidence"] == "none" and second["outcome"] is None


def test_cu_step_names_the_gates_closed_reasons_and_drops_anything_else(tmp_path: Path) -> None:
    """Human 2026-12-26 (false spend asks): the gate's reason ids go on the line as `why`; free text never."""
    log = StepsLog(tmp_path, FakeClock())
    step = {"agent": AGENT, "run": RUN, "step": 1, "member": "left_click", "gate": "confirm_must",
            "rules": ("always_confirm.spend",), "status": "done", "reason": None,
            "ms": {"hit": 3, "act": 9}}  # fmt: skip
    ours = ("verb:tap", "unlabelled-target", "money:press", "note:always_confirm.close", "floor:pay")
    free = [t for t in FREE_TEXT if t != "e12"]  # an element ref is token-shaped, and not screen text
    log.cu_step(**step, reasons=(*ours, *free, 7, None, "money:press"))
    log.cu_step(**step)
    log.close()
    [named, plain] = lines(tmp_path)
    assert named["why"] == list(ours) and "why" not in plain


def test_no_screen_text_reaches_the_why_field(tmp_path: Path) -> None:
    """The real gate on a vision click whose label, near text and value are screen text: the logged reasons
    hold none of it (the words are lower case and token-shaped, so only provenance keeps them out)."""
    from unit.safety.test_spend_form_fields import click, hit

    words = ("zorblax", "quuxpay", "frobnicate", "wibble99")
    decisions = [
        click(hit("AXButton", label="zorblax $4.99", near="quuxpay", value="frobnicate")),
        click(hit(None, near="zorblax buy", value="wibble99")),
        click(hit("AXTextField", label="frobnicate", near="quuxpay order", value="wibble99")),
        click(hit("AXButton", label="send zorblax", near="delete quuxpay")),
    ]
    log = StepsLog(tmp_path, FakeClock())
    for d in decisions:
        log.cu_step(agent=AGENT, run=RUN, step=1, member="left_click", gate=d.outcome.value, rules=d.rule_ids,
                    status="done", reason=None, ms={"hit": 1}, reasons=d.reasons)  # fmt: skip
    log.close()
    written = (tmp_path / next(p.name for p in tmp_path.iterdir() if p.suffix == ".jsonl")).read_text()
    assert '"why"' in written and "money:press" in written
    assert not any(w in written for w in words), written
