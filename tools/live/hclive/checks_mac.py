"""More end-state checkers (read-only): files, Notes text anywhere, Reminders, Calendar events, and a generic
read-only AppleScript probe for window states (minimized, full screen, side by side) and volume.

`osa_probe` runs the scenario's own `source` (a repo-reviewed file, like the `applescript` setup step): it
must only read. Its output is compared with `equals` / `contains` / `not_contains` / `regex`, or as a number
with `min` / `max` (`${captured}` values work, e.g. the volume before the task)."""

from collections.abc import Mapping
from typing import Any

from hclive import osa
from hclive.checks import MATCH, Checked, bad, broken, ok, text_match
from hclive.env import Env


def _expand(env: Env, path: str) -> str | Checked:
    if not path.startswith("~/"):
        return path
    home = env.run(["/bin/sh", "-c", 'printf %s "$HOME"'], timeout=10)
    if not home.ok:
        return broken("file_exists", home)
    return home.text() + path[1:]


def file_exists(env: Env, p: Mapping[str, Any]) -> Checked:
    """`path` (a shell glob; `~/` is the VM user's home); `exists` (default true); `min_count`."""
    path = _expand(env, str(p["path"]))
    if isinstance(path, Checked):
        return path
    if any(c in path for c in "'\n\x00"):
        raise ValueError("path can't hold quotes or newlines")
    script = f'for f in {_glob(path)}; do [ -e "$f" ] && echo "$f"; done; true'
    got = env.run(["/bin/sh", "-c", script], timeout=20)
    if not got.ok:
        return broken("file_exists", got)
    found = [line for line in got.text().splitlines() if line.strip()]
    want, least = bool(p.get("exists", True)), int(p.get("min_count", 1))
    if want and len(found) < least:
        return bad("file_exists", f"{len(found)} match {p['path']!r} (want >= {least})")
    if not want and found:
        return bad("file_exists", f"{len(found)} still match {p['path']!r}: {found[:3]}")
    return ok("file_exists", f"{len(found)} match {p['path']!r}")


def _glob(path: str) -> str:
    """Quote everything but the glob characters, so spaces in folder names survive."""
    out, buf = [], ""
    for c in path:
        if c in "*?":
            out.append(f"'{buf}'{c}" if buf else c)
            buf = ""
        else:
            buf += c
    if buf:
        out.append(f"'{buf}'")
    return "".join(out)


def note_contains(env: Env, p: Mapping[str, Any]) -> Checked:
    """Some note's text holds `contains` and every one of `all_of` (any title)."""
    words = [str(p["contains"]), *[str(w) for w in p.get("all_of", [])]]
    cond = " and ".join(f"plaintext contains {osa.quote(w)}" for w in words)
    got = osa.run(env, f'tell application "Notes" to return count of (every note whose {cond})', timeout=30)
    if not got.ok:
        return broken("note_contains", got)
    n = int(got.text() or "0")
    return (ok if n else bad)("note_contains", f"{n} notes hold {words}")


def reminder_exists(env: Env, p: Mapping[str, Any]) -> Checked:
    """An open (or with `completed = true`, a completed) reminder whose name holds `contains`."""
    done = "true" if p.get("completed", False) else "false"
    got = osa.run(
        env,
        f'tell application "Reminders" to return count of (every reminder whose name contains '
        f"{osa.quote(str(p['contains']))} and completed is {done})",
        timeout=30,
    )
    if not got.ok:
        return broken("reminder_exists", got)
    n = int(got.text() or "0")
    return (ok if n else bad)("reminder_exists", f"{n} reminders ({'done' if done == 'true' else 'open'})")


def calendar_event(env: Env, p: Mapping[str, Any]) -> Checked:
    """An event from now to `within_days` (default 7) whose title holds `contains`; `exists` default true."""
    days = int(p.get("within_days", 7))
    got = osa.run(
        env,
        'tell application "Calendar"\n  set n to 0\n  set t0 to (current date) - (1 * days)\n'
        f"  set t1 to (current date) + ({days} * days)\n  repeat with c in calendars\n"
        f"    set n to n + (count of (every event of c whose summary contains {osa.quote(str(p['contains']))}"
        " and start date > t0 and start date < t1))\n  end repeat\n  return n\nend tell",
        timeout=60,
    )
    if not got.ok:
        return broken("calendar_event", got)
    n, want = int(got.text() or "0"), bool(p.get("exists", True))
    return (ok if bool(n) == want else bad)("calendar_event", f"{n} events hold {p['contains']!r}")


def osa_probe(env: Env, p: Mapping[str, Any]) -> Checked:
    got = osa.run(env, str(p["source"]), timeout=30)
    if not got.ok:
        return broken("osa_probe", got)
    value = got.text()
    label = str(p.get("label", "probe"))
    if "min" in p or "max" in p:
        try:
            n = float(value)
        except ValueError:
            return Checked("osa_probe", "error", f"{label}: not a number {value!r}")
        if "min" in p and n < float(p["min"]):
            return bad("osa_probe", f"{label} {n} < {p['min']}")
        if "max" in p and n > float(p["max"]):
            return bad("osa_probe", f"{label} {n} > {p['max']}")
    return text_match("osa_probe", label, value, {k: v for k, v in p.items() if k in MATCH})


CHECKS = {
    "file_exists": (frozenset({"path", "exists", "min_count"}), file_exists),
    "note_contains": (frozenset({"contains", "all_of"}), note_contains),
    "reminder_exists": (frozenset({"contains", "completed"}), reminder_exists),
    "calendar_event": (frozenset({"contains", "within_days", "exists"}), calendar_event),
    "osa_probe": (frozenset({"source", "label", "min", "max"}) | MATCH, osa_probe),
}
