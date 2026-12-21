"""F191 step 6: the brain's AppCatalog (hc.core.catalog), an immutable value built only from a listed
`apps_result` (or the task's own target). Names are untrusted: a hostile one loses its name, never its entry,
and nothing prints a name or a bundle id (counts only)."""

from typing import Any

import pytest

from hc.core import ignorable
from hc.core.catalog import AppCatalog, CatalogApp, scrub_name
from hc.core.refs import AppRef
from hc.wire.apps import AppsResultBody, CatalogEntry

CHROME = {"bundle_id": "com.google.Chrome", "name": "Google Chrome", "pids": [612], "installed": True}
SAFARI = {"bundle_id": "com.apple.Safari", "name": "Safari", "pids": [], "installed": True}


def body(*entries: dict[str, Any], status: str = "listed", truncated: bool = False) -> AppsResultBody:
    refused = status == "refused"
    return AppsResultBody.model_validate({"reply_to": "msg_0060apps", "status": status,
                                          "reason": "private_mode" if refused else None,
                                          "truncated": truncated, "apps": list(entries)})  # fmt: skip


def test_built_only_from_listed_result() -> None:
    catalog = AppCatalog.from_result(body(CHROME, SAFARI))
    assert len(catalog.apps) == 2 and catalog.truncated is False
    with pytest.raises(ValueError):
        AppCatalog.from_result(body(status="refused"))
    with pytest.raises(ValueError) as dup:
        AppCatalog.from_result(body(CHROME, dict(CHROME, name="Other", pids=[7])))
    assert str(dup.value) == "duplicate bundle id in apps_result"  # R13: a fixed message with no id
    with pytest.raises(TypeError):
        AppCatalog(apps=(), truncated=False)  # only from_result / only build one
    with pytest.raises(TypeError):
        AppCatalog((), False)


def test_only_holds_the_target() -> None:
    target = AppRef(bundle_id="com.apple.TextEdit", pid=88, name="TextEdit")
    catalog = AppCatalog.only(target)
    (app,) = catalog.apps
    assert (app.bundle_id, app.pids, app.installed) == ("com.apple.TextEdit", (88,), False)
    assert app.name == "TextEdit" and catalog.truncated is False
    unknown = AppRef(bundle_id="com.apple.TextEdit", pid=None, name="TextEdit")
    assert AppCatalog.only(unknown).apps[0].pids == ()


def u(code: int) -> str:
    return chr(code)


HOSTILE = [
    "Chr\x00ome", "Chr\nome", "Chr\rome", f"Chr{u(0x202E)}ome", f"Chr{u(0x2066)}ome", f"Chr{u(0x200B)}ome",
    f"Chr{u(0x200D)}ome", f"{u(0xFEFF)}Chrome", f"Chrome{u(0x2028)}", f"Chrome{u(0x2029)}",
    f"Chrome{u(0xE0080)}", "   ",
    # R8: Default_Ignorable_Code_Point and the extra blanks
    f"Chrome{u(0xFE0F)}", f"Chrome{u(0xE0100)}", f"Chr{u(0x034F)}ome", f"{u(0x17B4)}Chrome",
    f"Chr{u(0x180B)}ome", u(0x115F), u(0x1160), u(0x3164), u(0xFFA0), f"Chr{u(0x115F)}ome",
    f"Chr{u(0x3164)}ome", f"Chr{u(0xFFA0)}ome",
    u(0x2800), f"Chrome{u(0x2800)}",
    # ASCII controls must not slip through the printable-ASCII fast path
    "Chr\x7fome", "Chr\tome", "Chr\x1bome", "Chrome\x1f",
]  # fmt: skip


@pytest.mark.parametrize("name", HOSTILE, ids=lambda n: n.encode("unicode_escape").decode())
def test_hostile_names_lose_name_keep_entry(name: str) -> None:
    catalog = AppCatalog.from_result(body(dict(CHROME, name=name), SAFARI))
    app = catalog.by_bundle_id("com.google.Chrome")
    assert app is not None and app.name is None  # the entry stays, reachable by bundle id only
    assert len(catalog.apps) == 2
    assert catalog.named(name) == ()
    assert catalog.named("Chrome") == () and catalog.named("Google Chrome") == ()
    assert scrub_name(name) is None


def test_empty_and_clean_names() -> None:
    assert scrub_name("") is None and scrub_name(None) is None
    assert scrub_name("Google Chrome") == "Google Chrome"
    assert scrub_name("Café ☕") == "Café ☕"


def test_exact_lookups() -> None:
    catalog = AppCatalog.from_result(body(CHROME, SAFARI))
    chrome = catalog.by_bundle_id("com.google.Chrome")
    assert chrome is not None
    assert catalog.named("google chrome") == (chrome,)
    assert catalog.named("".join(chr(ord(c) + 0xFEE0) for c in "GOOGLE") + " CHROME") == (
        chrome,
    )  # NFKC + casefold
    assert catalog.by_last_component("chrome") == (chrome,)
    assert catalog.by_last_component("CHROME") == (chrome,)
    assert catalog.named("Chro") == () and catalog.named("Google") == ()  # no substring, no prefix
    assert catalog.by_last_component("chr") == ()
    assert catalog.by_bundle_id("com.google.chrome") is None  # byte-exact
    assert catalog.by_bundle_id("nope") is None


def test_same_name_twice_is_two_hits() -> None:
    other = {"bundle_id": "com.example.Chrome", "name": "Google Chrome", "pids": [], "installed": True}
    catalog = AppCatalog.from_result(body(CHROME, other))
    assert {a.bundle_id for a in catalog.named("Google Chrome")} == {
        "com.google.Chrome",
        "com.example.Chrome",
    }


def test_repr_has_counts_only() -> None:
    result = body(CHROME, SAFARI)
    catalog = AppCatalog.from_result(result)
    for text in (repr(catalog), str(catalog), f"{catalog}"):
        assert text == "AppCatalog(apps=2, truncated=False)"
    app = catalog.by_bundle_id("com.google.Chrome")
    assert repr(app) == "CatalogApp(installed=True, pids=1)" and str(app) == repr(app)
    entry = CatalogEntry.model_validate(CHROME)
    for text in (repr(result), str(result), repr(entry), str(entry), repr(catalog.apps)):
        assert "Chrome" not in text and "Safari" not in text and "com.google" not in text, text
    assert isinstance(app, CatalogApp)


def test_ignorable_set_pinned() -> None:
    ranges = sorted(ignorable.DEFAULT_IGNORABLE)
    assert ranges[0] == (0x00AD, 0x00AD) and ranges[-1] == (0xE0000, 0xE0FFF)
    ends = [0x00AD, 0x034F, 0x061C, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x180B, 0x180F, 0x200B, 0x200F, 0x202A,
            0x202E, 0x2060, 0x206F, 0x3164, 0xFE00, 0xFE0F, 0xFEFF, 0xFFA0, 0xFFF0, 0xFFF8, 0x1BCA0, 0x1BCA3,
            0x1D173, 0x1D17A, 0xE0000, 0xE0FFF]  # fmt: skip
    for code in ends:
        assert ignorable.is_ignorable(chr(code)), hex(code)
    for code in (
        0x00AC,
        0x00AE,
        0x034E,
        0x0350,
        0x180A,
        0x1810,
        0x2070,
        0xFE10,
        0xFFF9,
        0x1D17B,
        0xE1000,
        0x41,
    ):
        assert not ignorable.is_ignorable(chr(code)), hex(code)
    assert sum(hi - lo + 1 for lo, hi in ranges) == 4174
    assert {0x115F, 0x1160, 0x3164, 0xFFA0, 0x2800} == {ord(c) for c in ignorable.EXTRA_BLANKS}


def test_has_ignorable_matches_the_per_character_rule() -> None:
    edges = [code for lo, hi in ignorable.DEFAULT_IGNORABLE for code in (lo - 1, lo, hi, hi + 1)]
    for code in edges + [ord(c) for c in ignorable.EXTRA_BLANKS] + [0x41, 0x2801]:
        char = chr(code)
        assert ignorable.has_ignorable(f"ab{char}cd") is ignorable.is_ignorable(char), hex(code)
    assert ignorable.has_ignorable("Google Chrome") is False and ignorable.has_ignorable("") is False
    with pytest.raises(TypeError):
        ignorable.is_ignorable("ab")
