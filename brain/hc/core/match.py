"""Match form for untrusted text: what keyword rules (F012, F039, F045) and fence checks (F014) compare.

normalise(): read narrow spaces both ways (removed, and as a space); fold look-alikes; NFKD; drop combining
marks, format, control, surrogate and blank-looking filler characters; dashes become "-", typographic
apostrophes "'"; fold look-alikes to ASCII with the table generated from confusables.txt
(data/confusables.json, see tools/gen_confusables.py for the pinned version); casefold; fold once more
(lowercase look-alikes of capitals). It can't catch every spoof; callers confirm when unsure.
"""

import json
import re
import unicodedata
from functools import cache
from importlib.resources import files

_DROP_CATEGORIES = frozenset({"Mn", "Me", "Cf", "Cc", "Cs"})
# Default-ignorable or blank-rendering characters that are not in the categories above.
_BLANKS = frozenset("\u115f\u1160\u17b4\u17b5\u3164\uffa0\u2800")
BLANKS = _BLANKS  # public: the name floor (F039) also reads them as a word gap
# Thin, hair and other narrow spaces. They are read both ways: removed ("Se<thin>nd" -> "send") and as a
# space ("x<thin>Delete" -> "x delete"). Both readings go into the match form, so a keyword found in
# either one counts (over-confirming is the safe direction).
_NARROW = re.compile("[\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f]+")
_APOSTROPHES = frozenset("\u2018\u2019\u02bc\uff07\u2032")
FIELD_CAP = 4096
# Letters with no Unicode decomposition that confusables.txt doesn't list (F047 Rev 4): regional indicator
# symbols (U+1F1E6-1F1FF), negative circled (U+1F150-1F169) and negative squared (U+1F170-1F189) capitals.
# A flag emoji therefore reads as its two letters ("us"), which only ever over-matches.
_ENCLOSED = {base + i: chr(ord("a") + i) for base in (0x1F1E6, 0x1F150, 0x1F170) for i in range(26)}


def _data() -> dict[str, object]:
    loaded: dict[str, object] = json.loads(
        files("hc.core.data").joinpath("confusables.json").read_text(encoding="utf-8")
    )
    return loaded


@cache
def _table() -> dict[int, str]:
    mapping = _data()["map"]
    assert isinstance(mapping, dict)
    return {ord(k): str(v) for k, v in mapping.items()}


def lookalikes() -> dict[str, str]:
    """The generated look-alike table (character -> ASCII letter or digit)."""
    return {chr(k): v for k, v in _table().items()}


def version() -> str:
    return str(_data()["version"])


def normalise(text: str) -> str:
    if _NARROW.search(text):
        return _fold(_NARROW.sub("", text)) + " " + _fold(_NARROW.sub(" ", text))
    return _fold(text)


def _fold(text: str) -> str:
    table = _table()
    # Fold once before NFKD too: NFKD turns some look-alikes into other letters (lunate sigma -> final sigma).
    decomposed = unicodedata.normalize("NFKD", text.translate(_ENCLOSED).translate(table))
    kept = []
    for c in decomposed:
        category = unicodedata.category(c)
        if category in _DROP_CATEGORIES or c in _BLANKS:
            continue
        kept.append("-" if category == "Pd" else "'" if c in _APOSTROPHES else c)
    return "".join(kept).translate(table).casefold().translate(table).casefold()


def has_phrase(normalised_text: str, phrase: str, prefix: bool = False) -> bool:
    """Whole-word match (or word-start match when prefix=True). The words of a phrase may be joined by any run
    of space, '-' or '_', or by nothing ("sign out", "sign-out" and "signout" all match)."""
    words = [re.escape(w) for w in re.split(r"[\s\-_]+", phrase) if w]
    tail = "" if prefix else r"(?![a-z0-9])"
    return re.search(r"(?<![a-z0-9])" + r"[\s\-_]*".join(words) + tail, normalised_text) is not None
