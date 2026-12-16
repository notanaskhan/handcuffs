"""Edit docs/features.json safely: only `passes`, `evidence` and `notes` (CLAUDE.md hard rule).

    uv run python tools/features.py pass F013 "evidence text"
    uv run python tools/features.py note F019 "note text"     # appended to existing notes

Keeps the file's formatting (minimal text edit) and checks that nothing else changed.
"""

import json
import sys
from pathlib import Path

PATH = Path(__file__).parents[1] / "docs/features.json"


def _segment(text: str, fid: str) -> tuple[int, int]:
    start = text.index(f'"id": "{fid}"')
    end = text.find('"id": "F', start + 10)
    return start, len(text) if end == -1 else end


def _append(segment: str, field: str, value: str) -> str:
    key = f'"{field}": '
    i = segment.index(key) + len(key)
    j = i + 1
    while segment[j] != '"' or segment[j - 1] == "\\":
        j += 1
    old = json.loads(segment[i : j + 1])
    new = f"{old} {value}" if old else value
    return segment[:i] + json.dumps(new, ensure_ascii=False) + segment[j + 1 :]


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] not in ("pass", "note"):
        print(__doc__)
        return 2
    action, fid, value = argv
    text = PATH.read_text(encoding="utf-8")
    before = json.loads(text)
    start, end = _segment(text, fid)
    segment = text[start:end]
    if action == "pass":
        if '"passes": false' not in segment:
            print(f"{fid} is already passing")
            return 1
        segment = _append(segment.replace('"passes": false', '"passes": true', 1), "evidence", value)
    else:
        segment = _append(segment, "notes", value)
    updated = text[:start] + segment + text[end:]
    after = json.loads(updated)
    changed = {(a["id"], k) for a, b in zip(before, after, strict=True) for k in a if a[k] != b[k]}
    allowed = {(fid, "passes"), (fid, "evidence"), (fid, "notes")}
    if not changed or not changed <= allowed:
        print(f"refusing: unexpected changes {sorted(changed)}")
        return 1
    PATH.write_text(updated, encoding="utf-8")
    print(f"{fid}: changed {sorted(k for _, k in changed)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
