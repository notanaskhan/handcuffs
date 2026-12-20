"""Search-box Return (F186, spec S-2a, plan 4.2, ADR 0052): the one rule that decides whether a plain Return
lands in a search field or a pinned browser address bar (navigate) or not (send, exactly as today).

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
from hc.core.refs import AgentRef
from hc.safety import omnibox_pins
from hc.safety.labels import granted

if TYPE_CHECKING:
    from hc.safety.intent import TargetInfo
    from hc.safety.omnibox_pins import OmniboxPin

SEARCH_RETURN = "keys:search-return"
OMNIBOX_RETURN = "keys:omnibox-return"
WEB_SEARCH_FLAG = "web-search-field"  # R2-2: an in-page search field always asks
SEARCH_SUBROLE = "AXSearchField"  # kAXSearchFieldSubrole, AXRoleConstants.h (MacOSX27.3.sdk)
SECURE = "AXSecureTextField"  # kAXSecureTextFieldSubrole and the secure role
SEARCH_ROLE = "AXSearchField"
SUBROLE_ROLES = frozenset({"AXTextField", "AXComboBox"})  # L20: a combo box only with the search subrole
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


def _kind(
    combo: object, focus: Any, ok: object, bundle_id: object, pins: tuple[OmniboxPin, ...]
) -> str | None:
    if not plain_return(combo) or ok is not True or focus is None:
        return None
    if type(bundle_id) is not str or bundle_id.casefold() in LAUNCHERS:
        return None  # an unknown app may be a launcher
    if focus.window_default_button is not False:
        return None  # Rev 3: AppKit fires the window's default button on Return before the field sees it
    if focus.secure is not False or SECURE in (focus.role, focus.subrole):
        return None
    if focus.context != "none" or type(focus.in_web) is not bool:
        return None
    if _search_field(focus):
        if is_browser(bundle_id) and focus.in_web is False and not web_value(focus.value):
            return None  # R2-1: a browser-native search field navigates too
        return SEARCH_RETURN
    if _pinned(focus, bundle_id, pins) and web_value(focus.value):
        return OMNIBOX_RETURN
    return None


def search_kind(combo: object, focus: TargetInfo | None, ok: object, bundle_id: object, *,
                pins: tuple[OmniboxPin, ...] | None = None) -> str | None:  # fmt: skip
    """SEARCH_RETURN, OMNIBOX_RETURN or None (a send). `focus` comes from one resolver read by the caller;
    `ok` is that read's success. `pins` is a test seam; production reads omnibox_pins.PINS."""
    try:
        return _kind(combo, focus, ok, bundle_id, omnibox_pins.PINS if pins is None else pins)
    except Exception:
        return None


def keeps_send_card(labels: object, agent: AgentRef) -> bool:
    """D2 (L21, Sends-on unchanged): a qualifying Return keeps today's always-confirm send card unless the
    agent's labels are known and Sends is off."""
    try:
        got = granted(labels, agent)
        return got is None or got.sends is True
    except Exception:
        return True


__all__ = ["LAUNCHERS", "OMNIBOX_RETURN", "SEARCH_RETURN", "SEARCH_SUBROLE", "WEB_SEARCH_FLAG",
           "keeps_send_card", "plain_return", "search_kind", "web_value"]  # fmt: skip
