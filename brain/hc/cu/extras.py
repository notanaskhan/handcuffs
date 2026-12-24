"""vision-p2 (ADR 0076): our custom tools beside the computer use toolset, the "direct routes" (design
note § 4).

- `launch` {app}: open or switch to an app (the gate resolves the name to one bundle id).
- `open_url` {url, app?}: an http(s) address opened with exactly the browser the gate resolved (no `app`: the
  front app when it is a browser, else the model must name one). Local and private hosts are refused.
- `spotlight` {query}: ⌘Space, then the query pasted into Spotlight (Return is the model's next `key`).
- `space_left` / `space_right` {}: ⌃← / ⌃→ (switch Spaces).
- `paste` {text}: the text pasted at the focus (the user's pasteboard saved and put back).
- `files` {action, ...}: file operations in the user's home folder (file-tools, ADR 0079; hc.cu.files).
- `calendar`, `reminders`, `contacts` {action, ...}: background capabilities (ADR 0085; hc.cu.integrations).

sys-controls (ADR 0078): system controls that are slow or impossible by clicking pixels.
- `media` {action}: one system media or volume key (play_pause, next, previous, volume_up, volume_down,
  mute). Gated as the Apple keyboard's F-key chord for it (F7-F12), read against the focus like any key.
- `window` {action, app?}: full_screen, exit_full_screen, minimize, minimize_all, tile_left, tile_right,
  other_display on the app's focused window (no `app`: the front app). Gated like a `launch` of that app, so
  hard-deny resolves the name (look-alikes, password managers, System Settings and handcuffs are denied).

The docs (computer-use-tool, read 2026-12-23) allow custom tools in the same `tools` array as the toolset; a
custom tool's `tool_use` block has no `toolset_name`, so the pair (toolset_name, name) tells them apart. Every
input is bounds-checked here; a bad one is `CuParseError` with fixed text (never the input echoed back).
"""

import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit

from hc.cu import files, integrations
from hc.cu.errors import CuParseError
from hc.providers.cu_tools import MEDIA, SCHEMAS, WINDOW

__all__ = ["MEDIA_ACTIONS", "MEDIA_COMBO", "NAMES", "SCHEMAS", "WINDOW_ACTIONS", "check_url", "fields"]

NAMES = frozenset(
    {
        "launch",
        "open_url",
        "spotlight",
        "space_left",
        "space_right",
        "paste",
        "media",
        "window",
        "files",
        *integrations.TOOLS,
    }
)
MEDIA_ACTIONS = tuple(MEDIA)
# The Apple keyboard's media row: the chord the gate judges for each (the client posts the system key)
MEDIA_COMBO = {"previous": "f7", "play_pause": "f8", "next": "f9", "mute": "f10", "volume_down": "f11",
               "volume_up": "f12"}  # fmt: skip
WINDOW_ACTIONS = tuple(WINDOW)
APP_MAX, URL_MAX, QUERY_MAX, TEXT_MAX = 128, 2048, 200, 4000
SPACE_COMBO = {"space_left": "ctrl+left", "space_right": "ctrl+right"}
SPOTLIGHT_COMBO = "cmd+space"
_SCHEMES = frozenset({"http", "https"})
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet", ".corp")
_NUMERIC = re.compile(r"(0x[0-9a-f]*|[0-9]+)")


def check_url(value: Any) -> str:
    """The URL as given when it is a plain http(s) address with a host and no user info; else CuParseError."""
    if type(value) is not str or not value or len(value) > URL_MAX or not value.isprintable() or " " in value:
        raise CuParseError("Error: url must be one http or https address.")
    try:
        parts = urlsplit(value)
        host = parts.hostname
        _ = parts.port
    except ValueError:
        raise CuParseError("Error: url must be one http or https address.") from None
    if parts.scheme.casefold() not in _SCHEMES or not host or "@" in parts.netloc:
        raise CuParseError("Error: only http and https addresses can be opened, with no user name.")
    if _local(host):
        raise CuParseError("Error: local and private network addresses can't be opened here.")
    return value


def _local(host: str) -> bool:
    """Not a public internet host (security pass MEDIUM 1): loopback, private, link-local, CGNAT, reserved
    and unspecified addresses in any form a browser accepts (IPv4 shorthand, decimal, hex and octal parts:
    inet_aton's rules), single-label names and local-only suffixes. A public name that resolves to a
    private address (DNS rebinding, nip.io) is a known gap (ADR 0076)."""
    name = host.casefold().rstrip(".")
    if "." not in name and ":" not in name and not name.isdigit() and not name.startswith("0x"):
        return True  # a single label: an intranet or router name
    if name == "localhost" or name.endswith(_LOCAL_SUFFIXES):
        return True
    ip = _address(name.strip("[]"))
    return ip is not None and not ip.is_global


def _address(name: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(name)
    except ValueError:
        pass
    parts = name.split(".")
    if not all(part and _NUMERIC.fullmatch(part) for part in parts):
        return None
    try:  # inet_aton's rules: 1-4 parts, each decimal, 0x hex or 0 octal; the last fills the remaining bytes
        values = [int(p, 16) if p.startswith("0x") else int(p, 8) if len(p) > 1 and p[0] == "0" else int(p)
                  for p in parts]  # fmt: skip
        if len(values) > 4 or any(v > 255 for v in values[:-1]) or values[-1] >= 256 ** (5 - len(values)):
            raise ValueError
        number = 0
        for v in values[:-1]:
            number = number * 256 + v
        return ipaddress.IPv4Address(number * 256 ** (5 - len(values)) + values[-1])
    except ValueError:
        return ipaddress.IPv4Address(0)  # numeric but malformed: unspecified, so refused


def _text(value: Any, limit: int, field: str) -> str:
    if type(value) is not str or not value.strip():
        raise CuParseError(f"Error: {field} is required.")
    if len(value) > limit:
        raise CuParseError(f"Error: {field} may be at most {limit} characters.")
    return value


def _choice(data: dict[str, Any], allowed: tuple[str, ...], keys: frozenset[str]) -> str:
    """The one closed `action` value (exact spelling), with no other input keys than `keys`."""
    if set(data) - keys:
        raise CuParseError("Error: unexpected input for this tool.")
    action = data.get("action")
    if type(action) is not str or action not in allowed:
        raise CuParseError("Error: action must be one of: " + ", ".join(allowed) + ".")
    return action


def fields(tool_id: str, name: str, data: dict[str, Any]) -> dict[str, Any]:
    """The CuAction fields for one extra (CuAction(**fields))."""
    base: dict[str, Any] = {"tool_id": tool_id, "name": name, "extra": True}
    if name == "launch":
        base["text"] = _text(data.get("app"), APP_MAX, "app").strip()
    elif name == "open_url":
        base["url"] = check_url(data.get("url"))
        app = data.get("app")
        if app is not None:
            base["text"] = _text(app, APP_MAX, "app").strip()
    elif name == "spotlight":
        query = _text(data.get("query"), QUERY_MAX, "query")
        if "\n" in query or "\r" in query:
            raise CuParseError("Error: query is one line; press Return with the key action.")
        base["text"], base["combos"] = query, (SPOTLIGHT_COMBO,)
    elif name in SPACE_COMBO:
        if data:
            raise CuParseError("Error: this tool takes no input.")
        base["combos"] = (SPACE_COMBO[name],)
    elif name == "paste":
        base["text"] = _text(data.get("text"), TEXT_MAX, "text")
    elif name == "media":
        action = _choice(data, MEDIA_ACTIONS, frozenset({"action"}))
        base["control"], base["combos"] = action, (MEDIA_COMBO[action],)
    elif name == "window":
        base["control"] = _choice(data, WINDOW_ACTIONS, frozenset({"action", "app"}))
        app = data.get("app")
        if app is not None:
            base["text"] = _text(app, APP_MAX, "app").strip()
    elif name == "files":
        base["files"] = files.request(data)
    elif name in integrations.TOOLS:  # ADR 0085: calendar, reminders, contacts (no window opens)
        base["integration"] = integrations.request(name, data)
    else:
        raise CuParseError("Error: unknown tool.")
    return base
