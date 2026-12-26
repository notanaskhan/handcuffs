"""Release 3 smoke (docs/engine/plan.md § 5 R3.2-3, § 7): hover menus, sliders, frames, drags and the vision
route on the REAL live map of the self-made controls page (tests/fixtures/engine/controls.html), acted by the
real client actor and verifier (hc-map-check --serve). The probe is its own gate (self-made targets only);
the gated routes are covered by tests/unit/cu/test_cu_vision.py. Prints one JSON line per command (closed
values and timings), then the page's own status line (self-made test text).

Vision: the crop is `screencapture -R` of the page's visible part, shrunk to <= 1024 px (sips), sent with the
user's words to the computer-use model when HC_ANTHROPIC_KEY is set (env only; its usage gives the cost);
without a key the point comes from the page's own layout (an oracle), so the crop -> point -> hit check ->
click route still runs, minus the model.

    PAGE=controls.html tools/engine_smoke.sh
"""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "brain"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_reflex_smoke import Probe

from hc.cu import reflex_motion
from hc.cu.cost import Spend
from hc.engine import resolve, vision
from hc.wire.map import MapElement, MapResultBody

TAG = "0123abcd"
# the fixture's drawn canvas buttons (canvas pixels: x, y, w, h) and its icons in page order
DRAWN = {"launch": (30, 35, 140, 50), "reset": (210, 35, 140, 50)}
ICONS = {"settings": 0, "gear": 0, "bin": 1, "trash": 1, "star": 2}


def act(probe: Probe, body: MapResultBody, e: MapElement, kind: str, expect: str, text: str | None = None,
        drop: MapElement | None = None) -> dict[str, Any]:  # fmt: skip
    got: dict[str, Any] = json.loads(probe.ask({"op": "act", "version": body.map_version, "id": e.id,
                                                "kind": kind, "expect": expect, "text": text,
                                                "drop": drop.id if drop else None}))  # fmt: skip
    return got


def look(probe: Probe, text: str | None = None, plain: bool = False,
         also: str | None = None) -> MapResultBody:  # fmt: skip
    line = probe.ask({"op": "map", "lists": True, "text": text, "plain": plain, "also": also})
    probe.line()  # its map_ms line
    from hc.wire.codec import parse

    body: MapResultBody = parse(line).body  # type: ignore[assignment]
    return body


def status(body: MapResultBody) -> str | None:
    return next((t.label for t in body.texts if t.label.startswith("status=")), None)


def motion(probe: Probe, said: str, r: Any) -> dict[str, Any]:
    row: dict[str, Any] = {}
    if r.kind == "drag":
        body = look(probe, r.name, plain=True, also=r.text)
        src = reflex_motion.named(r.name, body)
        drop = reflex_motion.named(r.text, body, besides=src) if src else None
        if src is None or drop is None:
            return {"end": "no_target"}
        return act(probe, body, src, "drag", "any", drop=drop)
    body = look(probe, r.name, plain=True)
    trigger = reflex_motion.named(r.name, body)
    if trigger is None:
        return {"end": "no_target"}
    row["hover"] = act(probe, body, trigger, "hover", "menu")
    if r.kind == "hover_menu" and row["hover"].get("outcome") in ("confirmed", "no_effect"):
        before = {(e.role, e.label) for e in body.elements}
        menu = look(probe, r.text)
        item = reflex_motion._item(r.text or "", menu, before)
        row["item"] = act(probe, menu, item, "click", "any") if item else {"end": "no_item"}
    return row


def crop(view: Any) -> tuple[str, int, int]:
    """A JPEG of the view (global points), long edge <= 1024 px like the client's zoom: (path, w, h)."""
    out = Path(tempfile.mkdtemp(prefix="hcv-")) / "crop.jpg"
    subprocess.run(["screencapture", "-x", "-t", "jpg", "-R", f"{view.x},{view.y},{view.w},{view.h}",
                    str(out)], check=True)  # fmt: skip
    subprocess.run(["sips", "-Z", str(vision.EDGE_PX), str(out)], check=True, capture_output=True)
    got = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(out)], capture_output=True,
                         text=True, check=True).stdout.split()  # fmt: skip
    return str(out), int(got[got.index("pixelWidth:") + 1]), int(got[got.index("pixelHeight:") + 1])


def oracle(name: str, body: MapResultBody) -> tuple[float, float] | None:
    """The page's own layout (no model): a drawn canvas button or the n-th unlabelled icon, global points."""
    key = name.casefold().split()[0]
    canvas = next((e for e in body.elements if e.role == "AXImage" and not e.label), None)
    if key in DRAWN and canvas is not None:
        x, y, w, h = DRAWN[key]
        return canvas.x + 1 + x + w / 2, canvas.y + 1 + y + h / 2
    icons = [e for e in body.elements if e.role == "AXGroup" and not e.label and e.w < 60]
    if key in ICONS and len(icons) > ICONS[key]:
        e = icons[ICONS[key]]
        return e.x + e.w / 2, e.y + e.h / 2
    return None


async def model_point(said: str, name: str, view: Any, spend: Spend) -> tuple[float, float, float] | None:
    import base64

    from hc.providers.anthropic_cu import AnthropicCuConfig, AnthropicCuProvider
    from hc.providers.computer_use import CuImage

    path, w, h = crop(view)
    data = base64.b64encode(Path(path).read_bytes()).decode()
    system, text = vision.prompt(said, name, tag=TAG, width=w, height=h)
    provider = AnthropicCuProvider(AnthropicCuConfig(streamed=False))
    turn = await provider.point(system, text, CuImage("image/jpeg", data))
    spend.add(turn.usage, turn.model_ms)
    p = vision.read_reply(turn.text, w, h)
    if p is None:
        return None
    return view.x + (p.x + 0.5) * view.w / w, view.y + (p.y + 0.5) * view.h / h, p.confidence


def see(probe: Probe, said: str, name: str, spend: Spend) -> dict[str, Any]:
    body = look(probe, name)
    m = resolve.match(name, body.elements, view=body.view)
    if m.winner is not None:
        return {"end": "on_map"}
    t0 = time.monotonic()
    row: dict[str, Any] = {"route": "vision"}
    if os.environ.get("HC_ANTHROPIC_KEY"):
        got = asyncio.run(model_point(said, name, body.view, spend))
        row |= {"model_ms": spend.model_ms, "cost_micro_usd": spend.micro_usd(),
                "in_tokens": spend.input_tokens, "out_tokens": spend.output_tokens}  # fmt: skip
        point = got[:2] if got else None
        row["confidence"] = got[2] if got else None
    else:
        point, row["point_from"] = oracle(name, body), "oracle"
    if point is None:
        return row | {"end": "vision_none"}
    hit = json.loads(probe.ask({"op": "hit", "x": point[0], "y": point[1]}))
    facts = SimpleNamespace(role=hit.get("role") or None, label=hit.get("label") or None,
                            secure=bool(hit.get("secure")))  # fmt: skip
    row["agrees"] = vision.agrees(name, facts)
    row["hit_role"] = hit.get("role")
    if row["agrees"] not in ("named", "unlabelled"):
        return row | {"end": "vision_disagrees"}
    row["click"] = json.loads(probe.ask({"op": "click_at", "x": point[0], "y": point[1]}))
    row["vision_ms"] = int((time.monotonic() - t0) * 1000)
    return row


def one(probe: Probe, said: str, spend: Spend) -> dict[str, Any]:
    t0 = time.monotonic()
    r = resolve.heard(said)
    row: dict[str, Any] = {"said": said, "kind": r.kind if r else None}
    if r is None:
        return row | {"end": "no_reflex"}
    if r.kind in reflex_motion.KINDS:
        row |= motion(probe, said, r)
    elif r.kind == "choose" and r.name and r.text:
        body = look(probe)
        m = resolve.match(r.name, body.elements, view=body.view, accept=lambda e: e.role == "AXSlider")
        row |= act(probe, body, m.winner, "slide", "control", r.text) if m.winner else {"end": "no_target"}
    elif r.kind == "press" and r.name:
        body = look(probe, r.name)
        m = resolve.match(r.name, body.elements, view=body.view)
        if m.winner is not None:
            row |= act(probe, body, m.winner, "click", "any") | {"in_frame": m.winner.in_frame}
        else:
            row |= see(probe, said, r.name, spend)
    time.sleep(0.3)
    row["status"] = status(look(probe))
    row["said_to_done_ms"] = int((time.monotonic() - t0) * 1000)
    return row


def main() -> int:
    exe, pid, said_list = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
    probe = Probe(exe, pid, "force")
    spend = Spend("claude-sonnet-5-6")
    for said in said_list:
        print(json.dumps(one(probe, said, spend)))
    print(json.dumps({"vision_calls": spend.turns, "vision_cost_micro_usd": spend.micro_usd()}))
    assert probe.proc.stdin is not None
    probe.proc.stdin.close()
    probe.proc.wait(5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
