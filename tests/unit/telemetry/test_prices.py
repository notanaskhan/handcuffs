"""F116: the dated price table loader and the shipped table (docs/sprints/F116.md rev 2 items 2, 12, 13)."""

import datetime
import json
import re
from decimal import Decimal
from importlib.resources import files
from typing import Any

import pytest

from hc.core.spans import PRICE_MAX
from hc.providers.routing_config import LOCAL_PROVIDERS as ROUTING_LOCAL
from hc.telemetry import prices
from hc.telemetry.prices import PriceError, load_prices, parse_prices

TODAY = datetime.date(2026, 12, 17)
SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing"


def row(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"provider": "anthropic", "model": "claude-sonnet-5-5", "input": "2",
                            "output": "10",
                            "max_input_tokens": None, "valid_from": None, "valid_until": None,
                            "checked": "2026-12-17", "source": SOURCE}  # fmt: skip
    base.update(kw)
    return base


def table(*rows: dict[str, Any], **top: Any) -> str:
    body: dict[str, Any] = {"about": "test", "currency": "USD", "unit": "per_1m_tokens", "rows": list(rows)}
    body.update(top)
    return json.dumps(body)


def test_valid_table_parses_prices_as_exact_decimals() -> None:
    got = parse_prices(table(row(), row(model="claude-haiku-5-5", input="0.10", output="0.50",
                                        max_input_tokens=100000)), TODAY)  # fmt: skip
    assert got.available and got.date == TODAY
    (haiku,) = got.rows_for("anthropic", "claude-haiku-5-5")
    assert (
        haiku.input == Decimal("0.10")
        and haiku.output == Decimal("0.50")
        and haiku.max_input_tokens == 100000
    )
    assert haiku.checked == TODAY and haiku.source == SOURCE


def test_unknown_row_has_no_prices() -> None:
    got = parse_prices(table(row(input="unknown", output="unknown")), TODAY)
    (only,) = got.rows_for("anthropic", "claude-sonnet-5-5")
    assert only.input is None and only.output is None


BAD_PRICES = [
    2,
    2.0,
    "NaN",
    "Infinity",
    "-1",
    "+1",
    "1e3",
    "1E3",
    " 2",
    "2 ",
    "12345",
    "1.1234567",
    "0",
    "0.000000",
    "1000.000001",
    "1001",
    "",
    ".5",
    "5.",
    "0x10",
    "2,5",
    "\uff12",  # fullwidth digit two
    None,
    True,
]


@pytest.mark.parametrize("bad", BAD_PRICES)
def test_price_format_is_strict(bad: object) -> None:
    with pytest.raises(PriceError):
        parse_prices(table(row(input=bad)), TODAY)
    assert not load_prices(TODAY, raw=table(row(output=bad))).available


def test_price_cap_is_inclusive() -> None:
    assert PRICE_MAX == 1000
    got = parse_prices(table(row(input="1000", output="1000.000000")), TODAY)
    assert got.rows[0].output == Decimal(1000)


@pytest.mark.parametrize("raw", ['{"rows": NaN}', '{"rows": Infinity}', '{"a": -Infinity}'])
def test_json_constants_refused(raw: str) -> None:
    with pytest.raises(PriceError):
        parse_prices(raw, TODAY)


def test_mixed_unknown_and_number_refused() -> None:
    with pytest.raises(PriceError):
        parse_prices(table(row(input="unknown", output="10")), TODAY)


@pytest.mark.parametrize(
    "kw",
    [
        {"provider": "ollama"},
        {"provider": "lmstudio"},
        {"provider": "vllm"},
        {"provider": "fake"},
        {"provider": "whisper_cpp"},
        {"provider": "acme"},
        {"provider": "openrouter"},
        {"model": "https://evil.example/x"},
        {"model": ""},
        {"source": "http://platform.claude.com/docs/en/about-claude/pricing"},
        {"source": "https://evil.example/pricing"},
        {"source": "https://platform.claude.com.evil.example/p"},
        {"source": "https://user:pw@platform.claude.com/p"},
        {"source": "https://platform.claude.com:8443/p"},
        {"checked": "2026-12-18"},
        {"checked": "17/12/2026"},
        {"checked": "2026-02-30"},
        {"valid_from": "2027-01-02", "valid_until": "2027-01-01"},
        {"max_input_tokens": 0},
        {"max_input_tokens": True},
        {"max_input_tokens": 10**9 + 1},
        {"extra": "x"},
    ],
)
def test_bad_rows_refused(kw: dict[str, Any]) -> None:
    with pytest.raises(PriceError):
        parse_prices(table(row(**kw)), TODAY)


def test_future_checked_date_refused_against_today() -> None:
    raw = table(row(checked="2026-12-17"))
    assert parse_prices(raw, TODAY).available
    with pytest.raises(PriceError):
        parse_prices(raw, datetime.date(2026, 12, 16))


def test_duplicate_and_overlapping_rows_refused() -> None:
    with pytest.raises(PriceError):
        parse_prices(table(row(), row()), TODAY)
    with pytest.raises(PriceError):
        parse_prices(table(row(valid_until="2026-12-31"), row(valid_from="2026-12-31")), TODAY)
    ok = parse_prices(table(row(valid_until="2026-12-31"), row(valid_from="2027-01-01", input="3")), TODAY)
    assert len(ok.rows) == 2


def test_duplicate_json_keys_refused() -> None:
    raw = table(row()).replace('"input": "2"', '"input": "2", "input": "1"')
    with pytest.raises(PriceError):
        parse_prices(raw, TODAY)


@pytest.mark.parametrize("top", [{"currency": "EUR"}, {"unit": "per_token"}, {"rows": {}}, {"more": 1}])
def test_bad_top_level_refused(top: dict[str, Any]) -> None:
    with pytest.raises(PriceError):
        parse_prices(table(row(), **top), TODAY)


def test_size_and_row_caps() -> None:
    many = [row(model=f"m-{i}") for i in range(prices.MAX_ROWS + 1)]
    with pytest.raises(PriceError):
        parse_prices(table(*many), TODAY)
    with pytest.raises(PriceError):
        parse_prices(table(row(), about="x" * prices.MAX_BYTES), TODAY)


def test_errors_never_echo_values() -> None:
    with pytest.raises(PriceError) as err:
        parse_prices(table(row(model="secret-model-CANARY", input="CANARY")), TODAY)
    assert "CANARY" not in str(err.value)


def test_broken_table_is_unavailable_never_raises() -> None:
    for raw in ["", "not json", "[]", table(row(input="0"))]:
        got = load_prices(TODAY, raw=raw)
        assert not got.available and got.rows == ()


# --- the shipped table --------------------------------------------------------------------------------------


def shipped() -> dict[str, Any]:
    text = files("hc.telemetry.data").joinpath("prices.json").read_text(encoding="utf-8")
    assert re.search(r'"(input|output)"\s*:\s*[0-9-]', text) is None, "prices must be JSON strings"
    return dict(json.loads(text))


def test_shipped_table_loads_and_every_row_is_cited_and_dated() -> None:
    got = load_prices(TODAY)
    assert got.available and len(got.rows) >= 10
    for r in got.rows:
        assert r.source.startswith("https://") and r.checked <= TODAY
        assert r.provider not in ROUTING_LOCAL and r.provider != "fake"
        assert r in got.rows_for(r.provider, r.model)  # exact-match lookup works for every row
    assert got.date == datetime.date(2026, 12, 17)


def test_shipped_table_has_no_zero_or_float_prices() -> None:
    for r in shipped()["rows"]:
        for side in ("input", "output"):
            assert isinstance(r[side], str) and r[side] != "0"


def test_local_providers_match_routing() -> None:
    assert prices.LOCAL_PROVIDERS == ROUTING_LOCAL


def test_shipped_rows_include_the_checked_unknown_row() -> None:
    got = load_prices(TODAY)
    (pro,) = got.rows_for("gemini", "gemini-3.1-pro-preview")
    assert pro.input is None and pro.output is None
