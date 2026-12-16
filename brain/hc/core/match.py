"""Match form for untrusted text: what keyword rules (F012, F039, F045) and fence checks (F014) compare.

normalise(): fold look-alikes; NFKD; drop combining marks, format, control, surrogate and blank-looking
filler characters; dashes become "-", typographic apostrophes "'"; fold look-alikes to ASCII with the
table generated from confusables.txt (data/confusables.json, see tools/gen_confusables.py for the pinned
version); casefold; fold once more
(lowercase look-alikes of capitals). It can't catch every spoof; callers confirm when unsure.
"""

import json
import re
import unicodedata
from functools import cache
from importlib.resources import files

_DROP_CATEGORIES = frozenset({"Mn", "Me", "Cf", "Cc", "Cs"})
# Default-ignorable or blank-rendering characters that are not in the categories above.
_BLANKS = frozenset("ᅟᅠ឴឵ㅤﾠ⠀")
_APOSTROPHES = frozenset("\u2018\u2019\u02bc\uff07\u2032")
FIELD_CAP = 4096


@cache
def _table() -> dict[int, str]:
    data = json.loads(files("hc.core.data").joinpath("confusables.json").read_text(encoding="utf-8"))
    return {ord(k): v for k, v in data["map"].items()}


def lookalikes() -> dict[str, str]:
    """The generated look-alike table (character -> ASCII letter or digit)."""
    return {chr(k): v for k, v in _table().items()}


def version() -> str:
    data = json.loads(files("hc.core.data").joinpath("confusables.json").read_text(encoding="utf-8"))
    return str(data["version"])


def normalise(text: str) -> str:
    table = _table()
    # Fold once before NFKD too: NFKD turns some look-alikes into other letters (lunate sigma -> final sigma).
    decomposed = unicodedata.normalize("NFKD", text.translate(table))
    kept = []
    for c in decomposed:
        category = unicodedata.category(c)
        if category in _DROP_CATEGORIES or c in _BLANKS:
            continue
        kept.append("-" if category == "Pd" else "'" if c in _APOSTROPHES else c)
    return "".join(kept).translate(table).casefold().translate(table).casefold()


def has_phrase(normalised_text: str, phrase: str, prefix: bool = False) -> bool:
    """Whole-word match (or word-start match when prefix=True); words may be joined by space, '-' or '_'."""
    words = [re.escape(w) for w in re.split(r"[\s\-_]+", phrase) if w]
    tail = "" if prefix else r"(?![a-z0-9])"
    return re.search(r"(?<![a-z0-9])" + r"[\s\-_]+".join(words) + tail, normalised_text) is not None
