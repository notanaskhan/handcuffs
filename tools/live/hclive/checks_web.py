"""Browser and media checkers (read-only): the front tab's URL and title, tab count, scroll position,
whether a web video or Music / Spotify is playing.

"Is it playing" is checked twice, 1.5 s apart: the state must say playing AND the position must have moved,
so a player stuck on a spinner or an ad overlay with a paused main video doesn't pass. Web video reads the
page's first <video> element through the browser's Apple Events JavaScript (VM test profile only); Music and
Spotify read their own AppleScript `player state` and `player position`. MediaRemote (Now Playing) is a
private framework, so it isn't used."""

import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

from hclive import osa
from hclive.checks import MATCH, Checked, bad, broken, ok, text_match
from hclive.env import Env

Sleep = Callable[[float], None]
_sleep: list[Sleep] = [time.sleep]
VIDEO = (
    "(function(){var v=document.querySelector('video');if(!v)return 'none';"
    "return (v.paused||v.ended?'paused':'playing')+'|'+v.currentTime.toFixed(2)})()"
)
SCROLL_Y = "String(Math.round(window.scrollY))"
PLAYER = {"music": "Music", "spotify": "Spotify"}


def _front(env: Env, browser: str) -> tuple[str, str] | Checked:
    got = osa.run(env, osa.url_and_title(browser))
    if not got.ok:
        return broken("browser", got)
    url, _, title = got.text().partition("\n")
    return url.strip(), title.strip()


def browser_url(env: Env, p: Mapping[str, Any]) -> Checked:
    front = _front(env, p.get("browser", "chrome"))
    if isinstance(front, Checked):
        return Checked("browser_url", front.status, front.evidence)
    url = front[0]
    if "host" in p and urlsplit(url).hostname not in _hosts(str(p["host"])):
        return bad("browser_url", f"front tab {url!r} isn't on {p['host']!r}")
    if "same_page_as" in p and _page(url) != _page(str(p["same_page_as"])):
        return bad("browser_url", f"front tab {url!r} isn't {p['same_page_as']!r}")
    return text_match("browser_url", "front tab URL", url, {k: v for k, v in p.items() if k in MATCH})


def _hosts(host: str) -> set[str]:
    return {host, "www." + host} if not host.startswith("www.") else {host, host[4:]}


def _page(url: str) -> tuple[str, str]:
    """Host without www. and path without a trailing slash: the same page, whatever tracking query."""
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.")
    return host, parts.path.rstrip("/")


def browser_title(env: Env, p: Mapping[str, Any]) -> Checked:
    front = _front(env, p.get("browser", "chrome"))
    if isinstance(front, Checked):
        return Checked("browser_title", front.status, front.evidence)
    return text_match(
        "browser_title", "front tab title", front[1], {k: v for k, v in p.items() if k in MATCH}
    )


def browser_tab_count(env: Env, p: Mapping[str, Any]) -> Checked:
    got = osa.run(env, osa.tab_count(p.get("browser", "chrome")))
    if not got.ok:
        return broken("browser_tab_count", got)
    try:
        count = int(got.text())
    except ValueError:
        return Checked("browser_tab_count", "error", f"unreadable tab count {got.text()!r}")
    want = int(p["equals"])
    return (ok if count == want else bad)(
        "browser_tab_count", f"{count} tabs in the front window (want {want})"
    )


def page_scrolled(env: Env, p: Mapping[str, Any]) -> Checked:
    got = osa.run(env, osa.js(p.get("browser", "chrome"), SCROLL_Y))
    if not got.ok:
        return broken("page_scrolled", got)
    try:
        y = int(got.text())
    except ValueError:
        return Checked("page_scrolled", "error", f"unreadable scroll position {got.text()!r}")
    least = int(p.get("min_y", 100))
    return (ok if y >= least else bad)("page_scrolled", f"scrollY {y} (want >= {least})")


def parse_video(text: str) -> tuple[str, float] | None:
    state, _, pos = text.partition("|")
    if state not in ("playing", "paused"):
        return None
    try:
        return state, float(pos)
    except ValueError:
        return None


def parse_player(text: str) -> tuple[str, float, str] | None:
    """Music / Spotify: "state|position|artist" (state is AppleScript's: playing, paused, stopped)."""
    parts = text.split("|", 2)
    if len(parts) != 3:
        return None
    try:
        return parts[0], float(parts[1]), parts[2]
    except ValueError:
        return None


def _player_script(app: str) -> str:
    q = osa.quote(app)
    return (
        f'if application {q} is not running then return "stopped|0|"\ntell application {q}\n'
        '  set a to ""\n  try\n    set a to artist of current track\n  end try\n'
        '  return (player state as text) & "|" & (player position as text) & "|" & a\nend tell'
    )


def _read(env: Env, source: str, script: str) -> tuple[str, float, str] | Checked:
    got = osa.run(env, script)
    if not got.ok:
        return broken("media_state", got)
    if source in PLAYER:
        parsed = parse_player(got.text())
        if parsed is None:
            return Checked("media_state", "error", f"unreadable player state {got.text()!r}")
        return parsed
    if got.text() == "none":
        return bad("media_state", "no <video> on the front tab")
    video = parse_video(got.text())
    if video is None:
        return Checked("media_state", "error", f"unreadable video state {got.text()!r}")
    return video[0], video[1], ""


def media_state(env: Env, p: Mapping[str, Any]) -> Checked:
    """`source`: chrome | safari (the front tab's video) | music | spotify; `state`: playing | paused;
    optional `artist_contains` (players only, case-insensitive)."""
    source, want = str(p["source"]), str(p["state"])
    if want not in ("playing", "paused"):
        raise ValueError("state must be playing or paused")
    script = _player_script(PLAYER[source]) if source in PLAYER else osa.js(source, VIDEO)
    first = _read(env, source, script)
    if isinstance(first, Checked):
        return first
    _sleep[0](1.5)
    second = _read(env, source, script)
    if isinstance(second, Checked):
        return second
    moved = second[1] > first[1] + 0.2
    playing = first[0] == "playing" and second[0] == "playing" and moved
    paused = second[0] != "playing" and not moved
    seen = f"{source}: {first[0]}@{first[1]:.1f}s -> {second[0]}@{second[1]:.1f}s"
    if (want == "playing" and not playing) or (want == "paused" and not paused):
        return bad("media_state", f"{seen}, wanted {want}")
    artist = p.get("artist_contains")
    if artist is not None and str(artist).casefold() not in second[2].casefold():
        return bad("media_state", f"{seen}, artist {second[2]!r} lacks {artist!r}")
    return ok("media_state", f"{seen}" + (f", artist {second[2]!r}" if second[2] else ""))


CHECKS = {
    "browser_url": (frozenset({"browser", "host", "same_page_as"}) | MATCH, browser_url),
    "browser_title": (frozenset({"browser"}) | MATCH, browser_title),
    "browser_tab_count": (frozenset({"browser", "equals"}), browser_tab_count),
    "page_scrolled": (frozenset({"browser", "min_y"}), page_scrolled),
    "media_state": (frozenset({"source", "state", "artist_contains"}), media_state),
}
