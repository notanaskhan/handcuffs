"""Hints (docs/general-agent.md § 2, ADR 0081): the one data file for app- and site-specific shortcuts on the
computer-use path (hc/cu/hints.toml). They only make things faster; the planner works without them.

`examples()` is the open_url examples, or () when HC_HINTS is "0" / "off" / "false" (the hints-off runs) or
the file can't be read (a broken hints file never stops a task). Read once per process. Never a gate input.
"""

import functools
import importlib.resources
import os
import tomllib
from typing import Final

OFF: Final = frozenset({"0", "off", "false", "no"})
URL_MAX: Final = 200
COUNT_MAX: Final = 8
WORDS_MAX: Final = 64


def enabled() -> bool:
    return os.environ.get("HC_HINTS", "").strip().casefold() not in OFF


@functools.cache
def _read() -> tuple[str, ...]:
    try:
        text = importlib.resources.files("hc.cu").joinpath("hints.toml").read_text(encoding="utf-8")
        data = tomllib.loads(text)
        urls = data["examples"]["open_url"]
    except OSError, KeyError, TypeError, tomllib.TOMLDecodeError:
        return ()
    if data.get("version") != 1 or not isinstance(urls, list):
        return ()
    ok = [u for u in urls if isinstance(u, str) and u.startswith("https://") and len(u) <= URL_MAX]
    return tuple(ok[:COUNT_MAX])


def examples(on: bool | None = None) -> tuple[str, ...]:
    return _read() if (enabled() if on is None else on) else ()


@functools.cache
def _words(section: str, key: str) -> tuple[str, ...]:
    try:
        text = importlib.resources.files("hc.cu").joinpath("hints.toml").read_text(encoding="utf-8")
        data = tomllib.loads(text)
        got = data[section][key]
    except OSError, KeyError, TypeError, tomllib.TOMLDecodeError:
        return ()
    if not isinstance(got, list):
        return ()
    return tuple(w.casefold() for w in got if isinstance(w, str) and 0 < len(w) <= 60)[:WORDS_MAX]


def words(section: str, key: str, on: bool | None = None) -> tuple[str, ...]:
    """The engine's word lists (docs/engine/plan.md § 10.3 advert words, consent choices): lower case, or ()
    when hints are off or the file can't be read."""
    return _words(section, key) if (enabled() if on is None else on) else ()


__all__ = ["enabled", "examples", "words"]
