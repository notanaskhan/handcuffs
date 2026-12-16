"""Match form for untrusted screen text: what the gate's keyword rules compare against (F012, F039, F045).

normalise(): NFKD; drop combining marks, format, control and surrogate characters; fold look-alike letters
to Latin; casefold. The look-alike table is curated from Unicode confusables.txt (Unicode 16.0) for every
letter our keyword sets use: Cyrillic, Greek, Latin small capitals and dotless i. Fullwidth forms are folded
by NFKD. It can't catch every possible spoof; over-confirming stays the safe direction.
"""

import re
import unicodedata

_DROP = frozenset({"Mn", "Me", "Cf", "Cc", "Cs"})
LOOKALIKES = {
    # Cyrillic
    "а": "a", "в": "b", "с": "c", "ԁ": "d", "е": "e", "һ": "h", "і": "i", "ј": "j", "к": "k", "ӏ": "l",
    "м": "m", "о": "o", "р": "p", "ԛ": "q", "г": "r", "ѕ": "s", "т": "t", "ц": "u", "ѵ": "v", "ԝ": "w",
    "х": "x", "у": "y", "А": "A", "В": "B", "С": "C", "Е": "E", "Н": "H", "І": "I", "Ј": "J", "К": "K",
    "М": "M", "О": "O", "Р": "P", "Ѕ": "S", "Т": "T", "Х": "X", "У": "Y", "Ԝ": "W",
    # Greek
    "α": "a", "β": "b", "ε": "e", "η": "n", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t",
    "υ": "u", "χ": "x", "Α": "A", "Β": "B", "Ε": "E", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N",
    "Ο": "O", "Ρ": "P", "Τ": "T", "Χ": "X", "Υ": "Y", "Ζ": "Z",
    # Latin small capitals and dotless i
    "ᴀ": "a", "ʙ": "b", "ᴄ": "c", "ᴅ": "d", "ᴇ": "e", "ꜰ": "f", "ɢ": "g", "ʜ": "h", "ɪ": "i", "ᴊ": "j",
    "ᴋ": "k", "ʟ": "l", "ᴍ": "m", "ɴ": "n", "ᴏ": "o", "ᴘ": "p", "ʀ": "r", "ꜱ": "s", "ᴛ": "t", "ᴜ": "u",
    "ᴠ": "v", "ᴡ": "w", "ʏ": "y", "ᴢ": "z", "ı": "i",
}  # fmt: skip
_TABLE = str.maketrans(LOOKALIKES)


def normalise(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    kept = "".join(c for c in decomposed if unicodedata.category(c) not in _DROP)
    return kept.translate(_TABLE).casefold()


def has_phrase(normalised_text: str, phrase: str) -> bool:
    """Whole-word match of a keyword phrase; its words may be joined by any run of space, '-' or '_'."""
    words = [re.escape(w) for w in re.split(r"[\s\-_]+", phrase) if w]
    pattern = r"(?<![a-z0-9])" + r"[\s\-_]+".join(words) + r"(?![a-z0-9])"
    return re.search(pattern, normalised_text) is not None
