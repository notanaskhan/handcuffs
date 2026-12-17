"""The test kit's leak check: strict (any 6 characters of a canary fail) yet free of chance matches."""

import string
from pathlib import Path

import pytest

from unit.hygiene.hygiene_kit import AT, CANARY_ALPHABET, Kit, rand

OUTPUT_CHARS = set(string.hexdigits.lower() + string.digits + string.ascii_lowercase)


def test_a_planted_partial_leak_fails(tmp_path: Path) -> None:
    kit = Kit(tmp_path)
    value = kit.canary(f"o.utside.{rand(6)}{AT}corp-mail.io")
    kit.check_clean("secret.key  0123456789ab  side.txt:1  fp:0123456789ab\n")
    for i in range(len(value) - 5):
        with pytest.raises(AssertionError, match="part of a matched value"):
            kit.check_clean(f"pii.email  0123456789ab  x{value[i : i + 6]}y:1  fp:0123456789ab\n")


def test_random_parts_share_no_character_with_hex_counts_or_lowercase_paths() -> None:
    assert CANARY_ALPHABET
    assert not set(CANARY_ALPHABET) & OUTPUT_CHARS
    assert "X" not in CANARY_ALPHABET  # `xxx` is a placeholder the detectors skip
    assert set(rand(200)) <= set(CANARY_ALPHABET)


@pytest.mark.parametrize("first", list(CANARY_ALPHABET))
def test_a_suffix_next_to_a_printed_path_never_reads_as_a_leak(tmp_path: Path, first: str) -> None:
    """The old flake: `o.utside.` + a random `t` made `side.t`, which the path `side.txt` holds."""
    kit = Kit(tmp_path)
    kit.canary(f"o.utside.{first}{rand(5)}{AT}corp-mail.io")
    kit.check_clean("secret.key  0123456789ab  side.txt:1  fp:0123456789ab\ninside.txt\n")
