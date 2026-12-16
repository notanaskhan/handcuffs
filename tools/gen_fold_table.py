"""Generate brain/hc/core/data/fold.json: every code point whose match form (hc.core.match) is ASCII letters
or digits, so hot paths can fold a whole line with one str.translate call (F014).

    uv run python tools/gen_fold_table.py

Scans all of U+0080..U+10FFFF once (a few seconds). Rerun whenever the confusables table changes; a test
checks the file matches what this script would produce for a sample of code points.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "brain"))
from hc.core.match import normalise  # noqa: E402

OUT = Path(__file__).parents[1] / "brain/hc/core/data/fold.json"
_NOT_ALNUM = re.compile(r"[^a-z0-9]+")


def fold_of(cp: int) -> str | None:
    if 0xD800 <= cp <= 0xDFFF:
        return None
    folded = _NOT_ALNUM.sub("", normalise(chr(cp)))
    return folded or None


def main() -> int:
    table = {}
    for cp in range(0x80, 0x110000):
        folded = fold_of(cp)
        if folded:
            table[chr(cp)] = folded
    OUT.write_text(json.dumps(table, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
                   encoding="utf-8")  # fmt: skip
    print(f"wrote {len(table)} entries to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
