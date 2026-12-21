"""Characters an app name may not carry (F191 Rev 1 R8): Unicode `Default_Ignorable_Code_Point`, pinned
here as explicit ranges, plus blanks that render as nothing but aren't default-ignorable.

Source: Unicode 16.0.0 `DerivedCoreProperties.txt`, property `Default_Ignorable_Code_Point` (4,174 code
points) https://www.unicode.org/Public/16.0.0/ucd/DerivedCoreProperties.txt . Pinned, never read at runtime:
Python's `unicodedata` has no such property, and a newer interpreter must not change what counts as hostile.
`EXTRA_BLANKS` lists the Hangul fillers again on purpose (they are also in the ranges) and adds U+2800 BRAILLE
PATTERN BLANK, which is a visible-width blank in most fonts. Used only by hc.core.catalog's name scrub.
One compiled character class (built from the pinned ranges, never edited by hand) answers both questions, so
a 2,000-name catalog scrubs inside its 5 ms budget (F191 step 10).
"""

import re

DEFAULT_IGNORABLE: frozenset[tuple[int, int]] = frozenset(
    {
        (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
        (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
        (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
        (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
    }
)  # fmt: skip
EXTRA_BLANKS = frozenset({"ᅟ", "ᅠ", "ㅤ", "ﾠ", "⠀"})
_RANGES = tuple(sorted(DEFAULT_IGNORABLE))
_CLASS = re.compile(
    "["
    + "".join(f"\\U{lo:08x}-\\U{hi:08x}" for lo, hi in _RANGES)
    + "".join(f"\\U{ord(c):08x}" for c in sorted(EXTRA_BLANKS))
    + "]"
)


def is_ignorable(char: str) -> bool:
    """True for one character that is default-ignorable or one of the extra blanks."""
    if len(char) != 1:
        raise TypeError("is_ignorable takes one character")
    return _CLASS.match(char) is not None


def has_ignorable(text: str) -> bool:
    """True if any character of `text` is default-ignorable or one of the extra blanks."""
    return _CLASS.search(text) is not None
