"""Reflex smoke (docs/engine/plan.md § 7): the brain's Resolver and Lists on the REAL live map of a
self-made page, pressed by the real client actor and verifier (hc-map-check --serve). The probe is its own
gate (self-made targets only); the gated route itself is covered by tests/unit/cu/test_cu_reflex.py. Run by
tools/engine_smoke.sh; prints one JSON line per command with closed values and timings.

    uv run --locked python tools/engine_reflex_smoke.py <probe> <pid> "select the first option" ...
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "brain"))

from hc.cu import hints
from hc.engine import consent, items, lists, resolve
from hc.engine.lists import box
from hc.wire.codec import parse
from hc.wire.map import MapElement, MapResultBody


class Probe:
    def __init__(self, exe: str, pid: int, flag: str) -> None:
        del flag  # Chrome is started with --force-renderer-accessibility; the probe never writes AX flags
        self.proc = subprocess.Popen([exe, str(pid), "--serve", "--boxes"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True, bufsize=1)  # fmt: skip

    def ask(self, request: dict[str, Any]) -> str:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(json.dumps(request) + "\n")
        self.proc.stdin.flush()
        return self.line()

    def line(self) -> str:
        assert self.proc.stdout is not None
        while not (got := self.proc.stdout.readline()).strip() and got:
            pass
        return got

    def map(self, text: str | None = None) -> tuple[MapResultBody, int]:
        line = self.ask({"op": "map", "lists": True, "text": text, "beyond": text is not None})
        assert self.proc.stdout is not None
        if '"error"' in line[:20]:
            raise SystemExit(f"probe: {line.strip()}")
        ms = json.loads(self.line()).get("map_ms", -1)
        body: MapResultBody = parse(line).body  # type: ignore[assignment]
        return body, ms

    def act(self, body: MapResultBody, e: MapElement, expect: str) -> dict[str, Any]:
        got: dict[str, Any] = json.loads(self.ask({"op": "act", "version": body.map_version, "id": e.id,
                                                   "kind": "click", "expect": expect}))  # fmt: skip
        return got


def choose(said: str, body: MapResultBody) -> tuple[MapElement | None, str]:
    reflex = resolve.heard(said)
    if reflex is None:
        return None, "no reflex"
    by_id = {e.id: e for e in body.elements}
    if reflex.kind == "press" and reflex.name:
        m = resolve.match(reflex.name, body.elements)
        return m.winner, m.reason
    found = lists.find(body, advert=hints.words("lists", "advert"))
    got = (items.for_extreme(found, reflex.extreme or "") if reflex.kind == "extreme"
           else items.for_position(found, reflex.index or 1))  # fmt: skip
    if got is None:
        return None, "no list fits"
    if isinstance(got, items.Ask):  # the reflex asks the fast model here; the smoke takes the top option
        item, why = got.options[0][1], "ask (took the top list)"
    elif got.item is not None:
        item, why = got.item, got.why
    else:
        real = got.found.real()
        at = resolve.item_index(reflex.index or 1, len(real))
        item, why = (real[at], real[at].why) if at is not None else (None, "out of range")
    return (by_id.get(item.action) if item and item.action else None), why


def banner_of(body: MapResultBody) -> consent.Banner | None:
    w = {k: hints.words("consent", k) for k in ("reject", "close", "accept", "banner")}
    return consent.find(body, reject=w["reject"], close=w["close"], accept=w["accept"], banner=w["banner"])


def _p50(rows: list[dict[str, Any]]) -> dict[str, int]:
    keys = ("map_ms", "find_ms", "check_ms", "act_ms", "verify_ms", "said_to_first_action_ms")
    out = {}
    for k in keys:
        vals = sorted(int(r[k]) for r in rows if isinstance(r.get(k), int))
        if vals:
            out[k] = vals[len(vals) // 2]
    return out


def main() -> int:
    exe, pid, flag, said_list = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4:]
    probe = Probe(exe, pid, flag)
    rows: list[dict[str, Any]] = []
    for said in said_list:
        t0 = time.monotonic()
        body, map_ms = probe.map()
        target, why = choose(said, body)
        resolved_ms = int((time.monotonic() - t0) * 1000)
        found = lists.find(body)
        if os.environ.get("SMOKE_DEBUG"):
            for g in body.groups:
                print("G", g.id, g.parent, g.role, g.subrole, g.x, g.y, g.w, g.h, file=sys.stderr)
            for e in body.elements:
                print("E", e.id, e.group, e.role, e.label, e.x, e.y, e.w, e.h, file=sys.stderr)
            for t in body.texts:
                print("T", t.group, t.label, t.x, t.y, t.w, t.h, file=sys.stderr)
        row: dict[str, Any] = {"said": said, "map_ms": map_ms, "elements": len(body.elements),
                               "groups": len(body.groups), "texts": len(body.texts),
                               "resolve_ms": resolved_ms,
                               "lists": len(found), "list_items": len(found[0].items) if found else 0,
                               "why": why, "target_role": target.role if target else None}  # fmt: skip
        if found and target is not None:  # the self-made page's own words: which item was chosen
            row["items"] = [i.text[:40] for i in found[0].items]
            row["chosen"] = next((i.index for i in found[0].items if i.action == target.id), None)
        if target is None:
            print(json.dumps(row))
            continue
        banner = banner_of(body)
        if banner is not None and banner.blocks(box(target)) and (choice := banner.choice(box(target))):
            row["banner"] = choice[1]
            dismissed = probe.act(body, next(e for e in body.elements if e.id == choice[0]), "any")
            row["banner_outcome"] = dismissed.get("outcome")
            body, _ = probe.map()
            target, why = choose(said, body)
            if target is None:
                print(json.dumps(row))
                continue
        expect = "page" if target.role == "AXLink" else "any"
        sent = time.monotonic()
        row["said_to_act_sent_ms"] = int((sent - t0) * 1000)
        done = probe.act(body, target, expect)
        keys = ("status", "outcome", "effect", "find_ms", "check_ms", "act_ms", "verify_ms", "reason")
        row |= {k: done.get(k) for k in keys}
        row["said_to_first_action_ms"] = row["said_to_act_sent_ms"] + sum(
            done.get(k, 0) for k in ("find_ms", "check_ms", "act_ms")
        )  # the up event lands at the end of act
        if done.get("outcome") != "confirmed" and os.environ.get("SMOKE_DEBUG"):
            row["raw"] = done
        print(json.dumps(row))
        rows.append(row)
        time.sleep(0.3)
    print(json.dumps({"flag": flag, "p50": _p50(rows)}))
    after, _ = probe.map()
    print(json.dumps({"after": "map", "elements": len(after.elements), "title": (after.title or "")[:40]}))
    assert probe.proc.stdin is not None
    probe.proc.stdin.close()
    probe.proc.wait(5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
