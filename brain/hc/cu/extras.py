"""vision-p2 (ADR 0076): our custom tools beside the computer use toolset, the "direct routes" (design
note § 4).

- `launch` {app}: open or switch to an app (the gate resolves the name to one bundle id).
- `open_url` {url, app?}: an http(s) address opened with exactly the browser the gate resolved (no `app`: the
  front app when it is a browser, else the model must name one). Local and private hosts are refused.
- `spotlight` {query}: ⌘Space, then the query pasted into Spotlight (Return is the model's next `key`).
- `space_left` / `space_right` {}: ⌃← / ⌃→ (switch Spaces).
- `paste` {text}: the text pasted at the focus (the user's pasteboard saved and put back).

The docs (computer-use-tool, read 2026-12-23) allow custom tools in the same `tools` array as the toolset; a
custom tool's `tool_use` block has no `toolset_name`, so the pair (toolset_name, name) tells them apart. Every
input is bounds-checked here; a bad one is `CuParseError` with fixed text (never the input echoed back).
"""

import ipaddress
from typing import Any
from urllib.parse import urlsplit

from hc.cu.errors import CuParseError
from hc.providers.cu_tools import SCHEMAS

__all__ = ["NAMES", "SCHEMAS", "check_url", "fields"]

NAMES = frozenset({"launch", "open_url", "spotlight", "space_left", "space_right", "paste"})
APP_MAX, URL_MAX, QUERY_MAX, TEXT_MAX = 128, 2048, 200, 4000
SPACE_COMBO = {"space_left": "ctrl+left", "space_right": "ctrl+right"}
SPOTLIGHT_COMBO = "cmd+space"
_SCHEMES = frozenset({"http", "https"})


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
    """Loopback, private, link-local and `.local` hosts: a page on the user's own machine or network."""
    name = host.casefold().rstrip(".")
    if name == "localhost" or name.endswith((".localhost", ".local")):
        return True
    try:
        ip = ipaddress.ip_address(name.strip("[]"))
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified


def _text(value: Any, limit: int, field: str) -> str:
    if type(value) is not str or not value.strip():
        raise CuParseError(f"Error: {field} is required.")
    if len(value) > limit:
        raise CuParseError(f"Error: {field} may be at most {limit} characters.")
    return value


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
    else:
        raise CuParseError("Error: unknown tool.")
    return base
