"""F186: pinned browser address bars and the address-bar value check (contract § 1.1 rule 6, § 1.2, D4, D8;
test steps 8 and 9). Uses the SYNTHETIC_* pins (never shipped); batch B B1 adds the fixture-driven tests."""

import pytest

from hc.safety import omnibox_pins
from hc.safety.intent import TargetInfo, classify
from hc.safety.search_return import OMNIBOX_RETURN, search_kind, web_value
from unit.safety.search_support import (
    CHROME,
    SAFARI,
    SEND_OFF,
    SEND_ON,
    SYNTHETIC_PINS,
    View,
    judge,
    keys,
    omnibox,
    short,
)


def kind(focus: TargetInfo, bundle: object = CHROME) -> str | None:
    return search_kind("return", focus, True, bundle, pins=SYNTHETIC_PINS)


@pytest.mark.parametrize("bundle", [CHROME, SAFARI])
def test_pinned_address_bar_navigates(bundle: str) -> None:
    assert kind(omnibox(bundle), bundle) == OMNIBOX_RETURN


@pytest.mark.parametrize("bundle", [CHROME, SAFARI])
def test_gate_allows_pinned_address_bar_with_unknown_ui(bundle: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(omnibox_pins, "PINS", SYNTHETIC_PINS)
    d = judge(omnibox(bundle), bundle=bundle, ui=None)  # a browser target: ui_language is always None
    assert short(d) == ("allow", ())
    assert classify(keys(bundle=bundle), View(omnibox(bundle))).reasons == (OMNIBOX_RETURN,)


def test_without_a_pin_chrome_stays_send(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(omnibox_pins, "PINS", ())  # chrome-focus: production now ships Chrome's pin
    assert search_kind("return", omnibox(), True, CHROME) is None
    assert short(judge(omnibox(), bundle=CHROME, ui=None)) == SEND_OFF


@pytest.mark.parametrize("bundle", ["com.github.Electron", "com.example.Browser", "COM.GOOGLE.CHROME",
                                    "com.google.Chrome.canary", "com.google.Chrome ", "com.google", None,
                                    7])  # fmt: skip
def test_other_bundles_send(bundle: object) -> None:
    assert kind(omnibox(), bundle) is None


@pytest.mark.parametrize(
    "focus",
    [
        omnibox(in_web=True),  # a page imitating the bar
        omnibox(in_web=None),
        omnibox(label="address and search bar"),
        omnibox(label="Address and search bar "),
        omnibox(label="Adress- und Suchleiste"),
        omnibox(label=None),
        omnibox(subrole="AXSearchFieldX"),
        omnibox(role="AXComboBox"),
        omnibox(context="dialog"),
        omnibox(context="consent"),
        omnibox(secure=True),
    ],
)
def test_near_miss_facts_send(focus: TargetInfo) -> None:
    assert kind(focus) is None


@pytest.mark.parametrize("default", [True, None])
def test_address_bar_in_a_window_with_a_default_button_is_send(default: object) -> None:
    from dataclasses import replace

    assert kind(replace(omnibox(), window_default_button=default)) is None  # type: ignore[arg-type]


@pytest.mark.parametrize("combo", ["cmd+return", "alt+return", "shift+return", "return+return"])
def test_address_bar_modifiers_send(combo: str) -> None:
    assert search_kind(combo, omnibox(), True, CHROME, pins=SYNTHETIC_PINS) is None


def test_imitation_in_page_bar_is_send_at_the_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(omnibox_pins, "PINS", SYNTHETIC_PINS)
    assert short(judge(omnibox(in_web=True), bundle=CHROME, ui=None)) == ("deny", ("label.sends",))
    assert short(judge(omnibox(in_web=True), bundle=CHROME, ui=None, sends=True, spends=True)) == SEND_ON


# --- step 9: the value check ----------------------------------------------------------------------------

NOT_WEB = [
    "javascript:alert(1)", "JavaScript:alert(1)", " JaVa\tScRiPt:x", "java​script:x", "‮javascript:x",
    "ｊａｖａｓｃｒｉｐｔ：x", "java\nscript:x", " javascript:x",
    "data:text/html,<b>x</b>", "file:///etc/hosts", "vbscript:x", "blob:https://x.test/1", "chrome://settings",
    "about:blank", "view-source:https://x.test", "javascript\u0000:x", "jav­ascript:x", "ftp://x.test",
    "localhost:3000", "how to: cook", "mailto:a@x.test",
    "@bookmarks", " @history lo-fi", "\uff20tabs", " javascript:x", "java\ud800script:x",
    None, "", "   ", "​", "x" * 4097, 5, b"https://x.test",
]  # fmt: skip
WEB = ["lo-fi music", "https://x.test", "HTTP://X.TEST", "youtube.com/results?q=a:b", "http:x", "a b c",
       "x" * 4096, "Ünïcode words"]  # fmt: skip


@pytest.mark.parametrize("value", NOT_WEB)
def test_value_not_web(value: object) -> None:
    assert web_value(value) is False
    assert kind(omnibox(value=value)) is None  # type: ignore[arg-type]


@pytest.mark.parametrize("value", WEB)
def test_value_web(value: str) -> None:
    assert web_value(value) is True
    assert kind(omnibox(value=value)) == OMNIBOX_RETURN
