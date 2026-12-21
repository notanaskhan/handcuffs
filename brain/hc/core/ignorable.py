"""Characters an app name may not carry (F191 Rev 1 R8): Unicode `Default_Ignorable_Code_Point`, pinned
here as explicit ranges, plus blanks that render as nothing but aren't default-ignorable.

Source: Unicode 16.0.0 `DerivedCoreProperties.txt`, property `Default_Ignorable_Code_Point` (4,174 code
points) https://www.unicode.org/Public/16.0.0/ucd/DerivedCoreProperties.txt . Pinned, never read at runtime:
Python's `unicodedata` has no such property, and a newer interpreter must not change what counts as hostile.
`EXTRA_BLANKS` lists the Hangul fillers again on purpose (they are also in the ranges) and adds U+2800 BRAILLE
PATTERN BLANK, which is a visible-width blank in most fonts. Used only by hc.core.catalog's name scrub.
"""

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


def is_ignorable(char: str) -> bool:
    """True for one character that is default-ignorable or one of the extra blanks."""
    if char in EXTRA_BLANKS:
        return True
    code = ord(char)
    return any(lo <= code <= hi for lo, hi in _RANGES)
