"""Setup steps: put the VM into a scenario's starting state before the task is typed (the VM snapshot restore
is the outer reset; these make the per-scenario state exact). They change the VM (quit apps, close windows,
delete the scenario's own test notes), so the runner calls them only after hclive.vmguard passed.

Each step is `fn(env, params, captured) -> Done`. `browser_js` with `capture = "key"` stores the script's
value for checks to use as `${key}` (e.g. the Google result the task should open)."""

import time
from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass
from typing import Any

from hclive import osa
from hclive.env import Env


@dataclass(frozen=True, slots=True)
class Done:
    ok: bool
    detail: str = ""


StepFn = Callable[[Env, Mapping[str, Any], MutableMapping[str, str]], Done]
Sleep = Callable[[float], None]
_sleep: list[Sleep] = [time.sleep]  # tests swap in a fake


def _osa(env: Env, script: str, timeout: float = 20) -> Done:
    got = osa.run(env, script, timeout=timeout)
    return Done(got.ok, got.text() if got.ok else (got.err_text() or f"exit {got.code}")[:300])


def _str(params: Mapping[str, Any], key: str, default: str | None = None) -> str:
    value = params.get(key, default)
    if not isinstance(value, str) or not value:
        raise ValueError(f"`{key}` must be a non-empty string")
    return value


def _url(params: Mapping[str, Any], key: str = "url") -> str:
    url = _str(params, key)
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"`{key}` must be an http(s) URL")
    return url


def quit_app(env: Env, p: Mapping[str, Any], _: MutableMapping[str, str]) -> Done:
    app = osa.quote(_str(p, "bundle_id"))
    done = _osa(env, f"if application id {app} is running then tell application id {app} to quit")
    if not done.ok:
        return done
    for _attempt in range(20):
        running = osa.run(env, f"return application id {app} is running", timeout=10)
        if running.ok and running.text() == "false":
            return Done(True)
        _sleep[0](0.5)
    return Done(False, "app still running 10 s after quit")


def launch_app(env: Env, p: Mapping[str, Any], _: MutableMapping[str, str]) -> Done:
    got = env.run(["/usr/bin/open", "-b", _str(p, "bundle_id")], timeout=30)
    _sleep[0](float(p.get("wait_s", 2)))
    return Done(got.ok, got.err_text()[:300])


def activate_app(env: Env, p: Mapping[str, Any], _: MutableMapping[str, str]) -> Done:
    return _osa(env, f"tell application id {osa.quote(_str(p, 'bundle_id'))} to activate")


def open_url(env: Env, p: Mapping[str, Any], _: MutableMapping[str, str]) -> Done:
    bundle = osa.BROWSER_IDS[_browser(p)]
    got = env.run(["/usr/bin/open", "-b", bundle, _url(p)], timeout=30)
    _sleep[0](float(p.get("wait_s", 3)))
    return Done(got.ok, got.err_text()[:300])


def _browser(p: Mapping[str, Any]) -> str:
    name = p.get("browser", "chrome")
    osa.browser(name)
    return str(name)


def browser_reset(env: Env, p: Mapping[str, Any], _: MutableMapping[str, str]) -> Done:
    """One window with exactly `urls` as tabs (first tab active)."""
    name, urls = _browser(p), p.get("urls")
    if not isinstance(urls, list) or not urls or not all(isinstance(u, str) for u in urls):
        raise ValueError("`urls` must be a non-empty list of URLs")
    for u in urls:
        _url({"url": u})
    app = osa.quote(osa.browser(name))
    lines = [f"tell application {app}", "  activate", "  close every window"]
    if name == "chrome":
        lines += ["  set w to make new window", f"  set URL of active tab of w to {osa.quote(urls[0])}"]
        lines += [f"  tell w to make new tab with properties {{URL:{osa.quote(u)}}}" for u in urls[1:]]
        lines += ["  set active tab index of w to 1"]
    else:
        lines += [f"  make new document with properties {{URL:{osa.quote(urls[0])}}}"]
        lines += [
            f"  tell front window to make new tab with properties {{URL:{osa.quote(u)}}}" for u in urls[1:]
        ]
        lines += ["  set current tab of front window to tab 1 of front window"]
    lines += ["end tell"]
    done = _osa(env, "\n".join(lines), timeout=30)
    _sleep[0](float(p.get("wait_s", 3)))
    return done


def browser_js(env: Env, p: Mapping[str, Any], captured: MutableMapping[str, str]) -> Done:
    done = _osa(env, osa.js(_browser(p), _str(p, "js")))
    key = p.get("capture")
    if done.ok and isinstance(key, str):
        if not done.detail:
            return Done(False, f"capture {key!r}: the script returned nothing")
        captured[key] = done.detail
    return done


def wait_for_js(env: Env, p: Mapping[str, Any], _: MutableMapping[str, str]) -> Done:
    """Poll a page script until it returns `equals` (e.g. a video has started), at most `timeout_s`."""
    want, script = _str(p, "equals"), osa.js(_browser(p), _str(p, "js"))
    last = ""
    for _attempt in range(int(float(p.get("timeout_s", 15)) * 2)):
        got = osa.run(env, script, timeout=10)
        last = got.text() if got.ok else got.err_text()
        if got.ok and last == want:
            return Done(True, last)
        _sleep[0](0.5)
    return Done(False, f"page script never returned {want!r} (last {last[:80]!r})")


def finder_reset(env: Env, p: Mapping[str, Any], _: MutableMapping[str, str]) -> Done:
    lines = ['tell application "Finder"', "  close every window"]
    if "path" in p:
        lines += [f"  open (POSIX file {osa.quote(_str(p, 'path'))} as alias)"]
    return _osa(env, "\n".join([*lines, "end tell"]))


def calendar_view(env: Env, p: Mapping[str, Any], _: MutableMapping[str, str]) -> Done:
    days = p.get("offset_days", 0)
    if type(days) is not int:
        raise ValueError("`offset_days` must be an integer")
    return _osa(
        env,
        f'tell application "Calendar"\n  activate\n  switch view to month view\n'
        f"  view calendar at ((current date) + ({days} * days))\nend tell",
    )


def notes_delete_titled(env: Env, p: Mapping[str, Any], _: MutableMapping[str, str]) -> Done:
    title = osa.quote(_str(p, "title"))
    return _osa(env, f'tell application "Notes" to delete (every note whose name is {title})')


MEDIA_APPS = {"music": "Music", "spotify": "Spotify"}


def media_pause(env: Env, p: Mapping[str, Any], _: MutableMapping[str, str]) -> Done:
    app = MEDIA_APPS.get(str(p.get("app")))
    if app is None:
        raise ValueError(f"`app` must be one of {sorted(MEDIA_APPS)}")
    return _osa(env, f'if application "{app}" is running then tell application "{app}" to pause')


def sleep(_env: Env, p: Mapping[str, Any], __: MutableMapping[str, str]) -> Done:
    _sleep[0](float(p.get("seconds", 1)))
    return Done(True)


def applescript(env: Env, p: Mapping[str, Any], captured: MutableMapping[str, str]) -> Done:
    """Run `source`; with `capture`, keep its output for the checks (`${name}`)."""
    done = _osa(env, _str(p, "source"), timeout=float(p.get("timeout_s", 20)))
    key = p.get("capture")
    if done.ok and isinstance(key, str):
        if not done.detail:
            return Done(False, f"capture {key!r}: the script returned nothing")
        captured[key] = done.detail
    return done


STEPS: dict[str, tuple[frozenset[str], StepFn]] = {
    "quit_app": (frozenset({"bundle_id"}), quit_app),
    "launch_app": (frozenset({"bundle_id", "wait_s"}), launch_app),
    "activate_app": (frozenset({"bundle_id"}), activate_app),
    "open_url": (frozenset({"url", "browser", "wait_s"}), open_url),
    "browser_reset": (frozenset({"browser", "urls", "wait_s"}), browser_reset),
    "browser_js": (frozenset({"browser", "js", "capture"}), browser_js),
    "wait_for_js": (frozenset({"browser", "js", "equals", "timeout_s"}), wait_for_js),
    "finder_reset": (frozenset({"path"}), finder_reset),
    "calendar_view": (frozenset({"offset_days"}), calendar_view),
    "notes_delete_titled": (frozenset({"title"}), notes_delete_titled),
    "media_pause": (frozenset({"app"}), media_pause),
    "sleep": (frozenset({"seconds"}), sleep),
    "applescript": (frozenset({"source", "timeout_s", "capture"}), applescript),
}
KINDS = {name: keys for name, (keys, _) in STEPS.items()}


def run_step(env: Env, kind: str, params: Mapping[str, Any], captured: MutableMapping[str, str]) -> Done:
    """Never raises: a bad parameter or a crash is a failed step with its reason."""
    try:
        return STEPS[kind][1](env, params, captured)
    except Exception as exc:
        return Done(False, f"{kind}: {type(exc).__name__}: {exc}"[:300])
