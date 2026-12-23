"""F186: the one search-Return rule (hc.safety.search_return) and the classifier's use of it.

Contract docs/sprints/F186.md § 1.1-1.3, D7, R2-1, R2-2; test steps 2-6 and 15 (property).
"""

import itertools
import random
from typing import Any

import pytest

from hc.core.action import IntentClass
from hc.core.browsers import is_browser
from hc.safety import omnibox_pins
from hc.safety.intent import KEY_ALIASES, TargetInfo, classify
from hc.safety.search_return import (
    AMBIGUOUS_RETURN,
    OMNIBOX_RETURN,
    SEARCH_RETURN,
    SEARCH_SUBROLE,
    plain_return,
    search_kind,
    web_value,
)
from unit.safety.search_support import (
    CHROME,
    CHROME_LABEL,
    FIXTURE,
    NOTES,
    SAFARI,
    SYNTHETIC_PINS,
    View,
    keys,
    search,
)

IC = IntentClass


def kind(focus: TargetInfo | None, combo: str = "return", bundle: object = NOTES, ok: bool = True) -> Any:
    return search_kind(combo, focus, ok, bundle, pins=SYNTHETIC_PINS)


def test_constant_is_the_sdk_subrole() -> None:
    assert SEARCH_SUBROLE == "AXSearchField"  # kAXSearchFieldSubrole, AXRoleConstants.h, MacOSX27.3.sdk


def test_every_shipped_pin_has_its_probe_fixture_and_matches_it() -> None:
    # D8 / M17 (chrome-focus): every pin has a fixture in the repo, its facts equal the fixture's, and every
    # fixture has a pin. Synthetic pins never ship.
    import json
    from pathlib import Path

    root = Path(__file__).parents[3]
    fixtures = sorted((root / "tests/fixtures/omnibox").glob("*.json"))
    assert {str(f.relative_to(root)) for f in fixtures} == {p.fixture for p in omnibox_pins.PINS}
    for pin in omnibox_pins.PINS:
        data = json.loads((root / pin.fixture).read_text(encoding="utf-8"))
        row = data["address_bar_row"]
        assert data["bundle_id"] == pin.bundle_id and data["browser_version"] == pin.browser_version
        assert (row["role"], row["subrole"], row["label"]) == (pin.role, pin.subrole, pin.label)
        assert row["in_web"] is False and row["secure"] is False
        assert "synthetic" not in (pin.browser_version, pin.macos_version, pin.probed)


@pytest.mark.parametrize("combo", ["return", "Return", "RETURN", "enter", "Enter"])
def test_plain_return(combo: str) -> None:
    assert plain_return(combo)


@pytest.mark.parametrize("combo", ["cmd+return", "shift+return", "alt+return", "ctrl+return",
                                   "cmd+shift+return", "return+return", "return+", "+return", " return",
                                   "return ", "return+a", "fn+return", "space", "tab", "", "r", "kp_enter",
                                   "numpadenter"])  # fmt: skip
def test_not_plain_return(combo: str) -> None:
    assert not plain_return(combo)


@pytest.mark.parametrize("bad", [None, 1, b"return", ["return"]])
def test_not_plain_return_non_str(bad: object) -> None:
    assert not plain_return(bad)


def test_return_names_match_the_classifier_aliases() -> None:
    assert {k for k, v in KEY_ALIASES.items() if v == "return"} | {"return"} == {"enter", "return"}


# --- step 2: the three qualifying focus shapes ------------------------------------------------------------


QUALIFYING = [
    search(),
    search(role="AXSearchField", subrole=None),
    search(role="AXComboBox"),
]


@pytest.mark.parametrize("focus", QUALIFYING)
@pytest.mark.parametrize("combo", ["return", "enter", "Return"])
def test_classify_qualifying(focus: TargetInfo, combo: str) -> None:
    result = classify(keys(combo), View(focus))
    assert result.intent is IC.NAVIGATE
    assert result.reasons == (SEARCH_RETURN,)
    assert result.needs_confirm is False


def test_classify_reads_focus_once() -> None:
    view = View(search())
    classify(keys(), view)
    assert view.calls == 1


def test_classify_resolver_error_is_todays_send() -> None:
    result = classify(keys(), View(search(), error=True))
    assert (result.intent, result.reasons) == (IC.SEND, ("keys:send:return", "always-confirm:send"))


# --- steps 3-6: still send ------------------------------------------------------------------------------

STILL_SEND = {
    "label-search-no-subrole": search(subrole=None),
    "near-search-youtube": search(subrole=None, label=None, near="Search YouTube"),
    "combo-no-subrole": search(role="AXComboBox", subrole=None),
    "combo-no-subrole-web": search(role="AXComboBox", subrole=None, in_web=True),
    "area-with-subrole": search(role="AXTextArea"),
    "chat-message": search(subrole=None, label="Message"),
    "subrole-x": search(subrole="AXSearchFieldX"),
    "subrole-space": search(subrole=" AXSearchField"),
    "subrole-lower": search(subrole="axsearchfield"),
    "subrole-short": search(subrole="AXSearch"),
    "button-with-subrole": search(role="AXButton"),
    "in-web-none": search(in_web=None),
    "search-role-in-web-none": search(role="AXSearchField", subrole=None, in_web=None),
    "secure-flag": search(secure=True),
    "secure-role": search(role="AXSecureTextField"),
    "secure-subrole": search(subrole="AXSecureTextField"),
    "search-role-secure": search(role="AXSearchField", subrole=None, secure=True),
    "sheet": search(context="sheet"),
    "dialog": search(context="dialog"),
    "popover": search(context="popover"),
    "consent": search(context="consent"),
    "context-unset": search(context=None),
}


@pytest.mark.parametrize("name", sorted(STILL_SEND))
def test_still_send_kind(name: str) -> None:
    assert kind(STILL_SEND[name]) is None


# return-smart (ADR 0072): single-line fields with no search structure are still a send to the classifier,
# marked for the decisions model (hc.safety.return_model), which asks unless it answers `search`.
AMBIGUOUS = frozenset({"label-search-no-subrole", "near-search-youtube", "combo-no-subrole",
                       "combo-no-subrole-web", "chat-message", "subrole-x", "subrole-space", "subrole-lower",
                       "subrole-short"})  # fmt: skip


@pytest.mark.parametrize("name", sorted(STILL_SEND))
def test_still_send_classify(name: str) -> None:
    result = classify(keys(), View(STILL_SEND[name]))
    marked = ("keys:send:return", AMBIGUOUS_RETURN) if name in AMBIGUOUS else ("keys:send:return",)
    assert (result.intent, result.reasons) == (IC.SEND, (*marked, "always-confirm:send"))


def test_focus_none_and_not_ok() -> None:
    assert kind(None) is None
    assert kind(search(), ok=False) is None


@pytest.mark.parametrize("combo", ["cmd+return", "shift+return", "alt+return", "ctrl+return",
                                   "cmd+shift+return", "return+return", "return+", "+return"])  # fmt: skip
def test_modifiers_send(combo: str) -> None:
    assert kind(search(), combo) is None


def test_weird_focus_objects_fail_closed() -> None:
    class Odd:
        def __getattr__(self, name: str) -> Any:
            raise RuntimeError(name)

    assert search_kind("return", Odd(), True, NOTES) is None  # type: ignore[arg-type]
    assert search_kind("return", search(secure=1), True, NOTES) is None  # type: ignore[arg-type]


# --- R2-2: in-page search fields always confirm -----------------------------------------------------------


def test_web_search_field_is_flagged() -> None:
    result = classify(keys(bundle=FIXTURE), View(search(in_web=True)))
    assert result.intent is IC.NAVIGATE
    assert result.reasons == (SEARCH_RETURN, "web-search-field")
    assert result.needs_confirm is True


@pytest.mark.parametrize("label,flag", [("検索", "unknown-language"), ("x" * 4097, "oversized-field")])
def test_flags_on_the_search_path(label: str, flag: str) -> None:
    result = classify(keys(), View(search(label=label)))
    assert result.reasons == (SEARCH_RETURN, flag)
    assert result.needs_confirm is True


# --- R2-1: a browser-native search field needs a web value ------------------------------------------------


@pytest.mark.parametrize("bundle", [CHROME, SAFARI])
@pytest.mark.parametrize("value", ["javascript:alert(1)", " JaVa\tScRiPt:x", None, "", "x" * 4097])
@pytest.mark.parametrize("focus", [search(), search(role="AXSearchField", subrole=None)])
def test_browser_native_search_needs_web_value(bundle: str, value: object, focus: TargetInfo) -> None:
    from dataclasses import replace

    assert kind(replace(focus, value=value), bundle=bundle) is None  # type: ignore[arg-type]


@pytest.mark.parametrize("bundle", [CHROME, SAFARI])
@pytest.mark.parametrize("value", ["lo-fi music", "https://x.test"])
def test_browser_native_search_with_web_value(bundle: str, value: str) -> None:
    assert kind(search(value=value), bundle=bundle) == SEARCH_RETURN


def test_non_browser_native_search_ignores_value() -> None:
    assert kind(search(value="javascript:alert(1)"), bundle=FIXTURE) == SEARCH_RETURN


@pytest.mark.parametrize("bundle", [None, 3])
def test_unknown_bundle_is_send(bundle: object) -> None:
    # Rev 3: an unknown bundle may be a launcher, so it is a send whatever the value.
    assert kind(search(value="javascript:x"), bundle=bundle) is None
    assert kind(search(value="lo-fi"), bundle=bundle) is None


# --- Rev 3 (security review MEDIUM): a window default button fires on Return before the field sees it ------


@pytest.mark.parametrize("default", [True, None, "yes", 1])
@pytest.mark.parametrize("focus", [search(), search(role="AXSearchField", subrole=None), search(in_web=True)])
def test_a_default_button_or_unknown_is_send(default: object, focus: TargetInfo) -> None:
    from dataclasses import replace

    assert kind(replace(focus, window_default_button=default)) is None  # type: ignore[arg-type]
    assert kind(replace(focus, window_default_button=default), bundle=FIXTURE) is None  # type: ignore[arg-type]


def test_brain_built_target_without_the_fact_is_send() -> None:
    assert kind(TargetInfo(role="AXTextField", subrole="AXSearchField", in_web=False, context="none")) is None


# --- Rev 3 LOW: command launchers run their top result on Return ------------------------------------------


@pytest.mark.parametrize("bundle", ["com.raycast.macos", "com.runningwithcrayons.Alfred",
                                    "at.obdev.LaunchBar", "com.apple.Spotlight", "com.apple.dt.Xcode",
                                    "COM.RAYCAST.MACOS"])  # fmt: skip
def test_launchers_are_send(bundle: str) -> None:
    assert kind(search(value="lo-fi"), bundle=bundle) is None


def test_in_page_search_in_browser_skips_value_check() -> None:
    assert kind(search(in_web=True, value="javascript:x"), bundle=CHROME) == SEARCH_RETURN


# --- step 15: fail-closed property ----------------------------------------------------------------------

ROLES = ["AXTextField", "AXComboBox", "AXSearchField", "AXTextArea", "AXSecureTextField", "AXButton", None]
SUBROLES = ["AXSearchField", None, "AXSecureTextField", "AXSearchFieldX", " AXSearchField", "axsearchfield",
            "AXSearch", "AXSEARCHFIELD", "AXSearchField "]  # fmt: skip
IN_WEB = [False, True, None]
DEFAULTS = [False, True, None]
CONTEXTS = ["none", "sheet", "dialog", "popover", "consent", None]
BUNDLES = [NOTES, CHROME, SAFARI, "com.google.Chrome.canary", "COM.GOOGLE.CHROME", "com.raycast.macos"]
LAUNCHERS = {"com.raycast.macos", "com.runningwithcrayons.alfred", "at.obdev.launchbar",
             "com.apple.spotlight", "com.apple.dt.xcode"}  # fmt: skip
COMBOS = ["return", "enter", "cmd+return", "shift+return", "return+return", "return+", "tab", "Return"]
LABELS = ["Search", CHROME_LABEL, None]
VALUES = ["lo-fi music", "javascript:x", None, "https://x.test", ""]


def oracle(role: Any, subrole: Any, in_web: Any, ctx: Any, secure: bool, bundle: Any, combo: Any, label: Any,
           value: Any, default: Any = False) -> str | None:  # fmt: skip
    """Written straight from contract § 1.1, R2-1 and Rev 3, independently of the implementation."""
    if combo.lower() not in ("return", "enter") or "+" in combo:
        return None
    if default is not False or not isinstance(bundle, str) or bundle.casefold() in LAUNCHERS:
        return None
    if secure or role == "AXSecureTextField" or subrole == "AXSecureTextField":
        return None
    if ctx != "none" or in_web not in (True, False):
        return None
    searchy = role == "AXSearchField" or (
        role in ("AXTextField", "AXComboBox") and subrole == "AXSearchField"
    )
    browser = is_browser(bundle)
    if searchy:
        if browser and in_web is False and not web_value(value):
            return None
        return SEARCH_RETURN
    for pin in SYNTHETIC_PINS:
        if (in_web is False and bundle == pin.bundle_id and role == pin.role and subrole == pin.subrole
                and label == pin.label and web_value(value)):  # fmt: skip
            return OMNIBOX_RETURN
    return None


def _check(role: Any, subrole: Any, in_web: Any, ctx: Any, secure: bool, bundle: Any, combo: Any, label: Any,
           value: Any, default: Any = False) -> None:  # fmt: skip
    focus = TargetInfo(role=role, label=label, value=value, secure=secure, context=ctx, subrole=subrole,
                       in_web=in_web, window_default_button=default)  # fmt: skip
    got = search_kind(combo, focus, True, bundle, pins=SYNTHETIC_PINS)
    want = oracle(role, subrole, in_web, ctx, secure, bundle, combo, label, value, default)
    assert got == want, (role, subrole, in_web, ctx, secure, bundle, combo, label, value)


def test_property_grid() -> None:
    for role, subrole, in_web, ctx, secure in itertools.product(
        ROLES, SUBROLES, IN_WEB, CONTEXTS, (False, True)
    ):
        for bundle, combo in itertools.product(BUNDLES, COMBOS):
            _check(role, subrole, in_web, ctx, secure, bundle, combo, "Search", "lo-fi music")


def test_property_omnibox_grid() -> None:
    for role, subrole, in_web, bundle, label, value in itertools.product(
        ["AXTextField", "AXComboBox"],
        [None, "AXSearchField", "AXSearchFieldX"],
        IN_WEB,
        BUNDLES,
        LABELS,
        VALUES,
    ):
        _check(role, subrole, in_web, "none", False, bundle, "return", label, value)


def test_property_random() -> None:
    rng = random.Random(186)
    for _ in range(20_000):
        _check(rng.choice(ROLES), rng.choice(SUBROLES), rng.choice(IN_WEB), rng.choice(CONTEXTS),
               rng.random() < 0.2, rng.choice(BUNDLES), rng.choice(COMBOS), rng.choice(LABELS),
               rng.choice(VALUES), rng.choice(DEFAULTS))  # fmt: skip


# --- F187 (ADR 0055, L21 reversed): keeps_send_card is gone; no search Return card in any profile ---


def test_keeps_send_card_is_gone() -> None:
    from hc.safety import search_return

    assert not hasattr(search_return, "keeps_send_card")
