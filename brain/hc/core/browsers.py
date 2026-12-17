"""Known web browsers (F030 security review LOW): static package data (`data/browsers.json`), read-only.

A browser shows web pages in their own language, whatever the Mac's UI language is, so the session gives
the gate no `ui_language` for a browser target (None: treated as non-English, fail closed). Bundle ids
compare casefolded.
"""

import functools
import json
from importlib.resources import files


@functools.cache
def browsers() -> frozenset[str]:
    """Casefolded bundle ids of the known browsers."""
    data = json.loads(files("hc.core.data").joinpath("browsers.json").read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("browsers"), list):
        raise ValueError("browsers.json must be version 1 with a browsers list")
    entries = data["browsers"]
    ids = [e["bundle_id"] for e in entries if isinstance(e, dict) and isinstance(e.get("bundle_id"), str)]
    if not ids or len(ids) != len(entries) or not all(ids):
        raise ValueError("every browser needs a bundle_id")
    return frozenset(str(i).casefold() for i in ids)


def is_browser(bundle_id: str) -> bool:
    return isinstance(bundle_id, str) and bundle_id.casefold() in browsers()
