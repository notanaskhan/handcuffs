"""The dated price table for cost estimates (F116, docs/sprints/F116.md rev 2; ADR 0014).

`data/prices.json` is read-only package data, checked in: never fetched, written or updated at runtime. Every
row names its provider and exact model id, input and output prices in USD per 1M tokens as decimal strings
(or exactly "unknown"), the day it was compared with its source (`checked`) and the source URL, which must be
the provider's own pricing page.

`parse_prices` is strict and raises PriceError with fixed messages that never echo a value. `load_prices`
never raises: a broken table is `available=False`, so every estimate is unknown, and a run is never blocked
(cost is disclosure, not safety).
"""

import datetime
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from importlib.resources import files
from typing import Any
from urllib.parse import urlsplit

from hc.core.spans import COUNT_MAX, PRICE_MAX
from hc.telemetry.timing import PROVIDERS, check_model

LOCAL_PROVIDERS = frozenset({"ollama", "lmstudio", "vllm"})  # never priced; equals routing's set (test)
# OpenRouter's price depends on the upstream model and route, so it is never priced from this table.
PRICED_PROVIDERS = PROVIDERS - LOCAL_PROVIDERS - {"fake", "whisper_cpp", "apple", "openrouter"}
SOURCE_HOSTS = frozenset({"platform.claude.com", "developers.openai.com", "aistudio.google.com"})
UNKNOWN = "unknown"
MAX_ROWS = 200
MAX_BYTES = 64 * 1024
_PRICE = re.compile(r"[0-9]{1,4}(\.[0-9]{1,6})?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
TOP_KEYS = frozenset({"about", "currency", "unit", "rows"})
ROW_KEYS = frozenset({"provider", "model", "input", "output", "max_input_tokens", "valid_from", "valid_until",
                      "checked", "source", "note"})  # fmt: skip
REQUIRED = ROW_KEYS - {"note"}


class PriceError(ValueError):
    """The price table is malformed. Messages are fixed and never carry a value from the file."""


@dataclass(frozen=True, slots=True)
class PriceRow:
    provider: str
    model: str
    input: Decimal | None  # None: the price is "unknown"
    output: Decimal | None
    max_input_tokens: int | None
    valid_from: datetime.date | None
    valid_until: datetime.date | None
    checked: datetime.date
    source: str

    def applies(self, today: datetime.date) -> bool:
        return (self.valid_from is None or self.valid_from <= today) and (
            self.valid_until is None or today <= self.valid_until
        )


@dataclass(frozen=True, slots=True)
class PriceTable:
    rows: tuple[PriceRow, ...]
    available: bool

    @property
    def date(self) -> datetime.date | None:
        """The table's date: the newest `checked` date of its rows."""
        return max((row.checked for row in self.rows), default=None)

    def rows_for(self, provider: str, model: str) -> tuple[PriceRow, ...]:
        """Exact matches only: no prefix, alias or family guessing."""
        return tuple(row for row in self.rows if row.provider == provider and row.model == model)


UNAVAILABLE = PriceTable((), False)


def load_prices(today: datetime.date, raw: str | None = None) -> PriceTable:
    """The shipped table (or `raw`, for tests); UNAVAILABLE when anything about it is wrong."""
    try:
        if raw is None:
            raw = files("hc.telemetry.data").joinpath("prices.json").read_text(encoding="utf-8")
        return parse_prices(raw, today)
    except Exception:
        return UNAVAILABLE


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise PriceError("price table has a duplicate key")
    return dict(pairs)


def _no_constant(_: str) -> Any:
    raise PriceError("price table has NaN or Infinity")


def parse_prices(raw: str, today: datetime.date) -> PriceTable:
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_BYTES:
        raise PriceError("price table is too large")
    try:
        top = json.loads(raw, object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except PriceError:
        raise
    except ValueError, RecursionError:
        top = None
    if not isinstance(top, dict) or set(top) != TOP_KEYS:
        raise PriceError("price table must be an object with about, currency, unit and rows")
    if top["currency"] != "USD" or top["unit"] != "per_1m_tokens" or not isinstance(top["about"], str):
        raise PriceError("price table must be USD per 1M tokens")
    rows = top["rows"]
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise PriceError(f"price table rows must be a list of at most {MAX_ROWS}")
    parsed = tuple(_row(item, today) for item in rows)
    _no_overlaps(parsed)
    return PriceTable(parsed, True)


def _row(item: object, today: datetime.date) -> PriceRow:
    if not isinstance(item, dict) or not REQUIRED <= set(item) <= ROW_KEYS:
        raise PriceError("a price row has missing or unknown fields")
    if "note" in item and (not isinstance(item["note"], str) or len(item["note"]) > 300):
        raise PriceError("a price row note must be a short string")
    provider, model = item["provider"], item["model"]
    if not isinstance(provider, str) or provider not in PRICED_PROVIDERS:
        raise PriceError("a price row names a provider that can't be priced")
    try:
        check_model(model)
    except TypeError, ValueError:
        raise PriceError("a price row has a bad model name") from None
    price_in, price_out = _price(item["input"]), _price(item["output"])
    if (price_in is None) != (price_out is None):
        raise PriceError("a price row must have both prices or neither (unknown)")
    checked = _date(item["checked"], required=True)
    assert checked is not None
    if checked > today:
        raise PriceError("a price row was checked in the future")
    valid_from, valid_until = _date(item["valid_from"]), _date(item["valid_until"])
    if valid_from is not None and valid_until is not None and valid_from > valid_until:
        raise PriceError("a price row's window ends before it starts")
    tier = _tier(item["max_input_tokens"])
    return PriceRow(provider, model, price_in, price_out, tier, valid_from, valid_until,
                    checked, _source(item["source"]))  # fmt: skip


def _price(value: object) -> Decimal | None:
    if value == UNKNOWN:
        return None
    if not isinstance(value, str) or not _PRICE.fullmatch(value):
        raise PriceError("a price must be a decimal string like 2 or 0.10, or unknown")
    price = Decimal(value)
    if not 0 < price <= PRICE_MAX:
        raise PriceError(f"a price must be above 0 and at most {PRICE_MAX}; use unknown when not known")
    return price


def _date(value: object, required: bool = False) -> datetime.date | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        raise PriceError("a price row date must be YYYY-MM-DD")
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise PriceError("a price row date doesn't exist") from None


def _tier(value: object) -> int | None:
    if value is None:
        return None
    if type(value) is not int or not 1 <= value <= COUNT_MAX:
        raise PriceError("max_input_tokens must be null or an int from 1")
    return value


def _source(value: object) -> str:
    if not isinstance(value, str) or len(value) > 300:
        raise PriceError("a price row source must be the provider's pricing page")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise PriceError("a price row source must be the provider's pricing page") from None
    if (parts.scheme != "https" or parts.hostname not in SOURCE_HOSTS or parts.username is not None
            or parts.password is not None or port is not None or parts.netloc != parts.hostname):  # fmt: skip
        raise PriceError("a price row source must be the provider's pricing page")
    return value


def _no_overlaps(rows: tuple[PriceRow, ...]) -> None:
    low, high = datetime.date.min, datetime.date.max
    seen: dict[tuple[str, str], list[tuple[datetime.date, datetime.date]]] = {}
    for row in rows:
        start, end = row.valid_from or low, row.valid_until or high
        windows = seen.setdefault((row.provider, row.model), [])
        if any(start <= other_end and other_start <= end for other_start, other_end in windows):
            raise PriceError("two price rows for one model overlap")
        windows.append((start, end))
