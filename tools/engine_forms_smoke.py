"""Forms smoke (docs/engine/plan.md § 5 R2.3, § 7): the brain's forms reflexes (hc.engine.resolve, hc.cu
.reflex_target, hc.cu.form_dates) on the REAL live map of the self-made forms page, acted by the real client
actor and verifier (hc-map-check --serve). The probe is its own gate (self-made targets only); the gated route
is covered by tests/unit/cu/test_cu_forms.py. Run by `PAGE=forms.html tools/engine_smoke.sh`; prints one JSON
line per command with closed values and timings, then the page's own status line (self-made test text).

    uv run --locked python tools/engine_forms_smoke.py <probe> <pid> "type Dubai in From" ...
"""

import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "brain"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_reflex_smoke import Probe

from hc.cu import form_dates, form_options, reflex_target
from hc.engine import resolve
from hc.wire.map import MapElement, MapResultBody


class _Session:
    """What reflex_target reads of a session (its list memory key; the fast model is off here)."""

    agent = SimpleNamespace(id="agt_smoke")  # the probe's own (no brain session, no gate)
    tag = "t"
    stopped = False
    target = SimpleNamespace(name="probe")


RUNNER = SimpleNamespace(session=_Session())
SETTINGS = SimpleNamespace(asked_reader=None)


def act(probe: Probe, body: MapResultBody, e: MapElement, kind: str, expect: str,
        text: str | None) -> dict[str, Any]:  # fmt: skip
    got: dict[str, Any] = json.loads(probe.ask({"op": "act", "version": body.map_version, "id": e.id,
                                                "kind": kind, "expect": expect, "text": text}))  # fmt: skip
    return got


def calendar(probe: Probe, field: MapElement, iso: str) -> tuple[str, int]:
    """form_dates' picker route with the probe's presses: (end, presses)."""
    import datetime as dt

    day, presses, settles = dt.date.fromisoformat(iso), 0, 0
    opened = False
    for _ in range(30):
        snap, _ = probe.map()
        now = form_dates._same(snap, field) or field
        head = form_dates.heading(snap, now)
        if head is None:
            if opened:
                return "no_heading", presses
            opened = True
            presses += 1
            act(probe, snap, form_dates.opener(snap, now), "click", "any", None)
            continue
        year, month, node = head
        diff = (day.year * 12 + day.month) - (year * 12 + month)
        if diff:
            pair = form_dates.arrows(snap, node)
            if pair is None:
                return "no_arrows", presses
            presses += 1
            got = act(probe, snap, pair[1] if diff > 0 else pair[0], "click", "any", None)
            if got.get("reason") == "covered" and settles < 2:  # form_dates.Settle: the hit test catches up
                settles += 1
                time.sleep(float(__import__("os").environ.get("SETTLE_S", "0.3")))
                continue
            if got.get("outcome") not in ("confirmed", "no_effect"):  # texts only redraw: heading checked
                return f"arrow_{got.get('outcome')}_{got.get('reason')}", presses
            continue
        cell = form_dates.day_cell(snap, node, day)
        if cell is None:
            return "no_day", presses
        presses += 1
        act(probe, snap, cell, "click", "any", None)
        snap, _ = probe.map()
        target = form_dates._same(snap, field)
        if target is None:
            return "field_gone", presses
        check = act(probe, snap, target, "choose", "control", iso)
        return f"check_{check.get('outcome')}", presses
    return "too_many", presses


async def fill(probe: Probe, reflex: Any) -> dict[str, Any]:
    """The brain's own fill run (hc.cu.form_fill, with form_dates / form_options) with each gated map_act
    replaced by the probe's act (the probe is its own gate: self-made targets only)."""
    from hc.cu import form_fill, map_run

    steps: list[str] = []
    runner = SimpleNamespace(session=_Session(), state=SimpleNamespace(steps=0), last_sent=None)

    async def act_(runner: Any, tool_id: str, toolset: Any, snap: MapResultBody, e: MapElement, kind: str,
                   expected: str, text: str | None) -> Any:  # fmt: skip
        got = act(probe, snap, e, kind, expected, text)
        runner.state.steps += 1
        steps.append(f"{kind}:{e.role}:{got.get('outcome')}")
        out = None
        if got.get("outcome"):
            # what the form flows read of `input_result.map` (closed values from the probe's own line)
            out = SimpleNamespace(outcome=got["outcome"], effect_seen=got.get("effect", "none"))
        runner.last_sent = SimpleNamespace(map=out, reason=got.get("reason") or None)
        return SimpleNamespace(text="", is_error=got.get("status") != "done")

    async def look(text: str | None = None, boxes: bool = False) -> MapResultBody:
        del boxes  # the probe always runs pass C
        return probe.map(text)[0]

    map_run._act = act_  # type: ignore[assignment]
    done = await form_fill.run(runner, SETTINGS, reflex.parts, look)
    return {"end": done.verb.value, "message": done.text, "steps": steps}


async def one(probe: Probe, said: str) -> dict[str, Any]:
    t0 = time.monotonic()
    body, map_ms = probe.map()
    row: dict[str, Any] = {"said": said, "map_ms": map_ms}
    reflex = resolve.heard(said)
    if reflex is None:
        return row | {"end": "no_reflex"}
    if reflex.kind == "fill":
        return row | await fill(probe, reflex) | {"said_to_done_ms": int((time.monotonic() - t0) * 1000)}
    plan = await reflex_target.choose(RUNNER, SETTINGS, said, reflex, body)
    row["resolve_ms"] = int((time.monotonic() - t0) * 1000) - map_ms
    if not isinstance(plan, reflex_target.Plan):
        return row | {"end": "no_target"}
    row |= {"kind": plan.kind, "role": plan.element.role}
    done = act(probe, body, plan.element, plan.kind, plan.expected, plan.text)
    keys = ("status", "outcome", "effect", "reason", "find_ms", "check_ms", "act_ms", "verify_ms", "total_ms")
    row |= {k: done.get(k) for k in keys}
    if (
        plan.kind == "choose"
        and plan.text
        and (done.get("outcome"), done.get("effect")) == ("uncertain", "dialog")
    ):
        # the list is showing: the brain's own (here: the probe's) press of the option (hc.cu.form_options)
        listed, _ = probe.map(plan.text)
        option = form_options.best(listed, plan.element, plan.text)
        row["option"] = option.role if option else None
        if option is not None:
            pressed = act(probe, listed, option, "click", "any", None)
            row["option_outcome"] = pressed.get("outcome")
            row["option_ms"] = pressed.get("total_ms")
    if plan.kind == "choose" and done.get("outcome") == "no_effect" and plan.text and len(plan.text) == 10:
        row["calendar"], row["presses"] = calendar(probe, plan.element, plan.text)
    row["said_to_done_ms"] = int((time.monotonic() - t0) * 1000)
    return row


def main() -> int:
    exe, pid, said_list = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
    probe = Probe(exe, pid, "force")
    for said in said_list:
        print(json.dumps(asyncio.run(one(probe, said))))
        time.sleep(0.3)
    body, _ = probe.map()
    status = next((t.label for t in body.texts if t.label.startswith(("from=", "shape="))), None)
    print(json.dumps({"page_status": status}))
    assert probe.proc.stdin is not None
    probe.proc.stdin.close()
    probe.proc.wait(5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
