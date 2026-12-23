"""Search-box Return (F186, spec S-2a, plan 4.2, ADR 0052; return-smart, ADR 0071): the one rule that decides
whether a plain Return lands in a search field or a pinned browser address bar (navigate), in a field the
decisions model has to judge (`ambiguous_return`), or anywhere else (send, exactly as before).

Structural search (just runs; ADR 0071), after every check below: an AXSearchField; a pinned address bar; a
text field, combo box or text area under an ARIA search landmark (`in_search`); a web combo box whose AX says
it autocompletes (`autocomplete`, YouTube's box); a native text field or combo box in a toolbar
(`in_toolbar`). In a browser, a native field qualifies only with a web value (R2-1). Ambiguous (the
decisions model decides, return.v1, hc.safety.return_model): any other single-line text field or combo box,
and a text area whose AX says it autocompletes. Everything else, every multi-line editor without that fact
included, is a send.

AX facts only: role, subrole, `in_web` (under an AXWebArea), the modal container, the secure flag, the app's
bundle id. Screen text never qualifies a field; it can only take qualification away (the address-bar label pin
and the value check). Any missing, unknown, malformed, secure, modal or modified case is a send.

The classifier (hc.safety.intent) and the label stage both call `search_kind`; no other module decides on
`subrole` or `in_web` (tests/guardrails/test_search_return_static.py). Pure: no I/O, no logging; never raises.
"""

import re
import unicodedata
from typing import TYPE_CHECKING, Any

from hc.core.browsers import is_browser
from hc.core.match import FIELD_CAP
from hc.safety import omnibox_pins

if TYPE_CHECKING:
    from hc.safety.intent import TargetInfo
    from hc.safety.omnibox_pins import OmniboxPin

SEARCH_RETURN = "keys:search-return"
OMNIBOX_RETURN = "keys:omnibox-return"
LANDMARK_RETURN = "keys:search-landmark-return"  # ADR 0071: a field under an ARIA search landmark
COMBO_RETURN = "keys:search-combo-return"  # ADR 0071: a web combo box that autocompletes
TOOLBAR_RETURN = "keys:toolbar-return"  # ADR 0071: a native field in a toolbar (filter, find)
SEARCH_KINDS = frozenset({SEARCH_RETURN, LANDMARK_RETURN, COMBO_RETURN, TOOLBAR_RETURN})  # the field searches
# ADR 0071 security pass HIGH: these kinds keep the money, send-word and Spends-off floors (a checkout form's
# autocompleting address box submits on Return); hc.safety.return_model.structural_floor.
STRUCT_KINDS = frozenset({LANDMARK_RETURN, COMBO_RETURN, TOOLBAR_RETURN})
AMBIGUOUS_RETURN = "keys:return-ambiguous"  # ADR 0071: the decisions model judges it (return.v1)
WEB_SEARCH_FLAG = "web-search-field"  # R2-2: an in-page search field always asks
SEARCH_SUBROLE = "AXSearchField"  # kAXSearchFieldSubrole, AXRoleConstants.h (MacOSX27.3.sdk)
SECURE = "AXSecureTextField"  # kAXSecureTextFieldSubrole and the secure role
SEARCH_ROLE = "AXSearchField"
SUBROLE_ROLES = frozenset({"AXTextField", "AXComboBox"})  # L20: a combo box only with the search subrole
FIELD_ROLES = frozenset({"AXTextField", "AXComboBox"})  # single-line
AREA_ROLE = "AXTextArea"  # multi-line: a send unless a structure says otherwise
_RETURN_NAMES = frozenset({"return", "enter"})  # intent.KEY_ALIASES maps enter -> return (tested)
_COMBO_MAX = 200
# Rev 3 LOW: command launchers run their top result on Return (an app, a script, a URL). Casefolded, exact.
LAUNCHERS = frozenset({"com.raycast.macos", "com.runningwithcrayons.alfred", "at.obdev.launchbar",
                       "com.apple.spotlight", "com.apple.dt.xcode"})  # fmt: skip
_SCHEME = re.compile(r"[a-z][a-z0-9+.\-]*:")
_WEB_SCHEMES = frozenset({"http", "https"})


def plain_return(combo: object) -> bool:
    """Exactly one key, Return (or enter), no modifier, no empty part (contract D7)."""
    if type(combo) is not str or len(combo) > _COMBO_MAX:
        return False
    parts = combo.lower().split("+")
    return len(parts) == 1 and parts[0] in _RETURN_NAMES


def web_value(value: object) -> bool:
    """The field text, after NFKC, case folding and removing every control, format, surrogate, private-use,
    unassigned, separator and space character, is non-empty and starts with no scheme other than http(s)."""
    if type(value) is not str or len(value) > FIELD_CAP:
        return False
    text = unicodedata.normalize("NFKC", value).casefold()
    text = "".join(c for c in text if unicodedata.category(c)[0] not in "CZ" and not c.isspace())
    if not text or text.startswith("@"):  # Rev 3 LOW: @ shortcuts (bookmarks, history, tabs) aren't web
        return False
    found = _SCHEME.match(text)
    return found is None or found.group()[:-1] in _WEB_SCHEMES


def _search_field(focus: Any) -> bool:
    return focus.role == SEARCH_ROLE or (focus.role in SUBROLE_ROLES and focus.subrole == SEARCH_SUBROLE)


def _pinned(focus: Any, bundle_id: str, pins: tuple[OmniboxPin, ...]) -> bool:
    if focus.in_web is not False:
        return False
    return any(
        pin.bundle_id == bundle_id and pin.role == focus.role and pin.subrole == focus.subrole
        and pin.label == focus.label
        for pin in pins
    )  # fmt: skip


def _plain_field(combo: object, focus: Any, ok: object, bundle_id: object) -> bool:
    """The checks every non-send kind needs: a plain Return, a read focus in a known, non-launcher app, no
    window default button, not secure, a normal window, a known in_web."""
    if not plain_return(combo) or ok is not True or focus is None:
        return False
    if type(bundle_id) is not str or bundle_id.casefold() in LAUNCHERS:
        return False  # an unknown app may be a launcher
    if focus.window_default_button is not False:
        return False  # Rev 3: AppKit fires the window's default button on Return before the field sees it
    if focus.secure is not False or SECURE in (focus.role, focus.subrole):
        return False
    return focus.context == "none" and type(focus.in_web) is bool


def _native_ok(focus: Any, bundle_id: str) -> bool:
    """R2-1: in a browser, a field outside the page navigates on Return: only a web value qualifies it."""
    return not (is_browser(bundle_id) and focus.in_web is False and not web_value(focus.value))


def _structural(focus: Any, bundle_id: str) -> str | None:
    """ADR 0071: a field whose own AX structure says Return searches. Label text never qualifies."""
    if focus.role in (*FIELD_ROLES, AREA_ROLE) and focus.in_search is True:
        return LANDMARK_RETURN if _native_ok(focus, bundle_id) else None
    if focus.role == "AXComboBox" and focus.in_web is True and focus.autocomplete is True:
        return COMBO_RETURN
    if focus.role in FIELD_ROLES and focus.in_web is False and focus.in_toolbar is True:
        return TOOLBAR_RETURN if _native_ok(focus, bundle_id) else None
    return None


def _kind(
    combo: object, focus: Any, ok: object, bundle_id: object, pins: tuple[OmniboxPin, ...]
) -> str | None:
    if not isinstance(bundle_id, str) or not _plain_field(combo, focus, ok, bundle_id):
        return None
    if _search_field(focus):
        return SEARCH_RETURN if _native_ok(focus, bundle_id) else None
    if _pinned(focus, bundle_id, pins) and web_value(focus.value):
        return OMNIBOX_RETURN
    return _structural(focus, bundle_id)


def search_kind(combo: object, focus: TargetInfo | None, ok: object, bundle_id: object, *,
                pins: tuple[OmniboxPin, ...] | None = None) -> str | None:  # fmt: skip
    """SEARCH_RETURN, OMNIBOX_RETURN or None (a send). `focus` comes from one resolver read by the caller;
    `ok` is that read's success. `pins` is a test seam; production reads omnibox_pins.PINS."""
    try:
        return _kind(combo, focus, ok, bundle_id, omnibox_pins.PINS if pins is None else pins)
    except Exception:
        return None


def ambiguous_return(combo: object, focus: TargetInfo | None, ok: object, bundle_id: object, *,
                     pins: tuple[OmniboxPin, ...] | None = None) -> bool:  # fmt: skip
    """ADR 0071: a plain Return the structure can't place, which the decisions model judges (return.v1): no
    search kind, every `search_kind` check passed, and the focus is a single-line text field or combo box,
    or a text area whose AX says it autocompletes. Anything else (a send) is False. Never raises."""
    try:
        if search_kind(combo, focus, ok, bundle_id, pins=pins) is not None:
            return False
        if not isinstance(bundle_id, str) or not _plain_field(combo, focus, ok, bundle_id) or focus is None:
            return False
        if _search_field(focus) or (is_browser(bundle_id) and focus.in_web is False):
            return False  # R2-1: a browser's own field that didn't qualify (a script URL, @) stays a send
        if focus.role in FIELD_ROLES:
            return True
        return focus.role == AREA_ROLE and focus.autocomplete is True
    except Exception:
        return False


FIELD_KINDS = {"AXTextField": "text field", "AXComboBox": "combo box", AREA_ROLE: "text area"}


def field_facts(focus: TargetInfo) -> tuple[str, bool, bool | None]:
    """ADR 0071: what the return.v1 question may say about an ambiguous field: (kind, in a web page,
    autocompletes). Only for a focus `ambiguous_return` accepted (a KeyError otherwise)."""
    return FIELD_KINDS[str(focus.role)], focus.in_web is True, focus.autocomplete


__all__ = [
    "AMBIGUOUS_RETURN",
    "COMBO_RETURN",
    "LANDMARK_RETURN",
    "LAUNCHERS",
    "OMNIBOX_RETURN",
    "SEARCH_KINDS",
    "SEARCH_RETURN",
    "SEARCH_SUBROLE",
    "STRUCT_KINDS",
    "TOOLBAR_RETURN",
    "WEB_SEARCH_FLAG",
    "ambiguous_return",
    "field_facts",
    "plain_return",
    "search_kind",
    "web_value",
]  # fmt: skip
