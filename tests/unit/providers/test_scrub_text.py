"""F087: `scrub_text`, the one scrubbing entry point (core/redact.py, re-exported by providers/scrub.py).

Every key below is an obviously fake, key-shaped string whose length matches no real vendor key.
Over-masking is allowed and documented: any 32+ character run of `[A-Za-z0-9_-]` is masked, so UUIDs,
long hashes and long identifiers in ordinary text come out as `[redacted]`.
"""

import time
from typing import Any

import pytest

from hc.core import redact
from hc.providers import scrub as provider_scrub
from hc.providers.scrub import SCAN_LEN, scrub, scrub_text

DOTTED = "Fa.ke/To+ken.not.real.0001.abcd.efgh"  # 36 characters, no 32-run of [A-Za-z0-9_-]

SHAPES = [
    ("sk-FAKEnotreal0001", "FAKEnotreal0001"),
    ("sk-ant-FAKE-notreal-0001", "FAKE-notreal"),
    ("sk-proj-FAKEnotreal0001", "FAKEnotreal0001"),
    ("AIzaFAKEnotreal0001", "FAKEnotreal0001"),
    ("xai-FAKEnotreal0001", "FAKEnotreal0001"),
    ("gsk_FAKEnotreal0001", "FAKEnotreal0001"),
    ("key " + DOTTED, "To+ken"),
    ("token " + DOTTED, "To+ken"),
    ("secret: " + DOTTED, "To+ken"),
    ("bearer " + DOTTED, "To+ken"),
    ("Authorization: Bearer FAKEtok.en0001", "FAKEtok"),
    ("authorization: Basic RkFLRTpub3RyZWFs", "RkFLRTpub3RyZWFs"),
    ("x-api-key: FAKEnotreal0001", "FAKEnotreal0001"),
    ("x-goog-api-key: FAKEnotreal0001", "FAKEnotreal0001"),
    ("GET https://h.test/v1/m?alt=sse&key=FAKEnotreal0001", "FAKEnotreal0001"),
    ("GET https://h.test/v1/m?api_key=FAKEnotreal0001&alt=sse", "FAKEnotreal0001"),
    ("https://user:FAKEpw0001@h.test/v1", "FAKEpw0001"),
    ("sk" + chr(0x200B) + "-ant-FAKEnotreal0001", "FAKEnotreal0001"),  # zero-width split
    (chr(0xFF53) + chr(0xFF4B) + "-FAKEnotreal0001", "FAKEnotreal0001"),  # full-width prefix
    ("x-api-key" + chr(0x200D) + ": FAKEnotreal0001", "FAKEnotreal0001"),
]


@pytest.mark.parametrize(("text", "secret"), SHAPES)
def test_every_key_shape_is_masked(text: str, secret: str) -> None:
    for fn in (scrub_text, scrub):
        out = fn(f"failed: {text} (retry later)")
        assert secret not in out, out
        assert "[redacted]" in out
        assert out.startswith("failed: ")


@pytest.mark.parametrize("prefix", ["sk-", "sk-ant-", "AIza", "xai-", "gsk_"])
def test_the_mask_shows_no_prefix_or_length(prefix: str) -> None:
    short, long = scrub_text(prefix + "FAKEa0001"), scrub_text(prefix + "FAKEb" + "0001" * 6)
    assert short == long == "[redacted]"


NEAR_MISSES = [
    "Ask Siri to open the task-list",
    "desk_lamp and the risky monkey business",
    "press the key once",
    "the token was short",
    "0xdeadbeef a1b2c3d4 ff00ff",
    "HTTP 401 (code 401)",
    "API key missing (set HC_OPENAI_KEY)",
    "API key in HC_OPENAI_KEY has invalid characters",
    "stream ended early",
    "Click the Save button in Notes",
    "skip-intro and xai is a word, gsk alone too",
]


@pytest.mark.parametrize("text", NEAR_MISSES)
def test_near_misses_stay_intact(text: str) -> None:
    assert scrub_text(text) == text
    assert scrub(text) == text


def test_uuids_are_over_masked_by_design() -> None:
    assert scrub_text("id 550e8400-e29b-41d4-a716-446655440000 done") == "id [redacted] done"


def test_masking_is_idempotent() -> None:
    for text, _ in SHAPES:
        once = scrub_text(text)
        assert scrub_text(once) == once
        assert scrub(scrub(text)) == scrub(text)
    assert scrub_text("[redacted]") == "[redacted]" == scrub("[redacted]")


def test_exact_hc_env_values_are_masked(monkeypatch: Any) -> None:
    monkeypatch.setenv("HC_SCRUBTEST_KEY", "plainFAKEvalue42")
    monkeypatch.setenv("HC_SCRUBTEST_OTHER", "  anotherFAKE99\t")
    out = scrub_text("sent plainFAKEvalue42 and anotherFAKE99 along")
    assert out == "sent [redacted] and [redacted] along"


def test_env_values_are_read_on_every_call(monkeypatch: Any) -> None:
    assert scrub_text("plainFAKEvalue43") == "plainFAKEvalue43"
    monkeypatch.setenv("HC_SCRUBTEST_KEY", "plainFAKEvalue43")
    assert scrub_text("plainFAKEvalue43") == "[redacted]"
    monkeypatch.delenv("HC_SCRUBTEST_KEY")
    assert scrub_text("plainFAKEvalue43") == "plainFAKEvalue43"


@pytest.mark.parametrize("value", ["", "a", "abcdefg"])
def test_short_env_values_are_not_masked_elsewhere(monkeypatch: Any, value: str) -> None:
    monkeypatch.setenv("HC_SCRUBTEST_KEY", value)
    assert scrub_text("a cabbage and abcdefgh") == "a cabbage and abcdefgh"


def test_overlapping_env_values_are_masked_as_one_union(monkeypatch: Any) -> None:
    monkeypatch.setenv("HC_SCRUBTEST_A", "abcdFAKEwxyz")
    monkeypatch.setenv("HC_SCRUBTEST_B", "wxyz12345678")
    assert scrub_text("<abcdFAKEwxyz12345678>") == "<[redacted]>"
    assert scrub("<abcdFAKEwxyz12345678>") == "<[redacted]>"


def test_an_env_value_overlapping_a_pattern_does_not_hide_it(monkeypatch: Any) -> None:
    monkeypatch.setenv("HC_SCRUBTEST_KEY", "x-api-key")
    for fn in (scrub_text, scrub):
        out = fn("sent x-api-key: FAKEnotreal0010 ok")
        assert "FAKEnotreal" not in out and "x-api-key" not in out, out
        assert out == "sent [redacted] ok"


def test_only_hc_prefixed_env_names(monkeypatch: Any) -> None:
    monkeypatch.setenv("OTHER_SCRUBTEST_KEY", "plainFAKEvalue44")
    assert scrub_text("plainFAKEvalue44") == "plainFAKEvalue44"


def test_scrub_text_keeps_lines_and_length() -> None:
    text = "line one\nsk-FAKEnotreal0001\n" + "word " * 2000 + "\nend"
    out = scrub_text(text)
    assert out.splitlines()[:2] == ["line one", "[redacted]"]
    assert out.endswith("\nend") and len(out) > SCAN_LEN


def test_a_key_past_the_scan_length_is_masked() -> None:
    out = scrub_text("x " * 5000 + "token=FAKEnotreal0001 tail")
    assert "FAKEnotreal0001" not in out and out.endswith("[redacted] tail")


def test_one_token_longer_than_the_scan_is_a_fixed_mask() -> None:
    assert scrub("Q" + "w.x" * SCAN_LEN) == "[redacted]"
    assert scrub(" " * (SCAN_LEN + 5)) == ""  # nothing but blanks: nothing to mask


def test_a_key_across_the_short_scan_length_is_masked() -> None:
    out = scrub_text("x " * (SCAN_LEN // 2 - 4) + "sk-FAKEnotreal0001")
    assert "FAKE" not in out and out.endswith("x [redacted]")


def test_over_the_cap_is_dropped_whole() -> None:
    out = scrub_text("sk-FAKEnotreal0001 " + "y" * (redact.LOG_CAP + 1))
    assert out == "[log record too large]"


@pytest.mark.timing
@pytest.mark.parametrize(
    "body",
    ["a." * 32_000, ("x" * 31 + ".") * 2_000, "https://" * 8_000, "sk" + " " * 60_000, "key" * 20_000,
     "bearer " * 9_000, "x-api-key" * 7_000, "a@" * 32_000, ("q" * 31 + "\n") * 2_000],
)  # fmt: skip
def test_scrub_text_is_linear_up_to_the_cap(body: str) -> None:
    start = time.perf_counter()
    scrub_text(body)
    assert time.perf_counter() - start < 0.5


def test_one_pattern_set() -> None:
    assert provider_scrub.scrub is redact.scrub and provider_scrub.scrub_text is redact.scrub_text
