"""Editing smoke (2026-12-26 launch test: appending failed 5/5): on the self-made editing page, a click into a
text area must read as `confirmed` (`focus`), and v1.32 `append` must add the text at the end of a one-line
field, a text area and a content-editable box, never replacing what they hold. Acted by the real client actor
and verifier (hc-map-check --serve; the probe is its own gate: self-made targets only). Run by
`PAGE=editing.html tools/engine_smoke.sh`; prints one JSON line per step (closed values and timings), then the
page's own status line (self-made test text).

    uv run --locked python tools/engine_edit_smoke.py <probe> <pid>
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "brain"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_reflex_smoke import Probe

STEPS = (
    ("Draft body", "click", "any", None),
    ("Draft body", "append", "text", " This is a test."),
    ("Title", "append", "text", " (draft)"),
    ("Notes", "append", "text", "\nSecond note line."),
    ("Draft body", "append", "text", "\nBuy oat milk"),
)


def main() -> int:
    probe = Probe(sys.argv[1], int(sys.argv[2]), "force")
    for label, kind, expect, text in STEPS:
        body, _ = probe.map()
        e = next(x for x in body.elements if x.label == label)
        got = json.loads(probe.ask({"op": "act", "version": body.map_version, "id": e.id, "kind": kind,
                                    "expect": expect, "text": text}))  # fmt: skip
        keys = ("status", "outcome", "effect", "reason", "total_ms", "verify_ms")
        print(json.dumps({"label": label, "kind": kind, "role": e.role} | {k: got.get(k) for k in keys}))
        time.sleep(0.3)
    body, _ = probe.map()
    print(
        json.dumps({"page_status": [t.label for t in body.texts if t.label.startswith(("title=", "body="))]})
    )
    assert probe.proc.stdin is not None
    probe.proc.stdin.close()
    probe.proc.wait(5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
