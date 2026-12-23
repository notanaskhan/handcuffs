"""End-state checkers: read-only looks at the VM after a task (System Events, NSWorkspace through AppleScript,
browser tabs, Finder, Calendar, Notes). Each returns pass / fail / error with its evidence: `fail` means the
state is wrong (the agent's fault), `error` means the check couldn't read the state (the environment's).

Parsing is kept apart from reading (`parse_*`), so tests feed recorded outputs without a Mac."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from hclive import osa
from hclive.env import Env, Result

Status = Literal["pass", "fail", "error"]


@dataclass(frozen=True, slots=True)
class Checked:
    kind: str
    status: Status
    evidence: str

    @property
    def passed(self) -> bool:
        return self.status == "pass"


CheckFn = Callable[[Env, Mapping[str, Any]], Checked]
_VAR = re.compile(r"\$\{([a-z_][a-z0-9_]{0,40})\}")


def substitute(params: Mapping[str, Any], captured: Mapping[str, str]) -> dict[str, Any]:
    """`${key}` in a string parameter becomes the value a setup step captured (a missing key: ValueError)."""

    def one(value: Any) -> Any:
        if not isinstance(value, str):
            return value

        def repl(m: re.Match[str]) -> str:
            if m.group(1) not in captured:
                raise ValueError(f"nothing captured as {m.group(1)!r}")
            return captured[m.group(1)]

        return _VAR.sub(repl, value)

    return {k: one(v) for k, v in params.items()}


def ok(kind: str, evidence: str) -> Checked:
    return Checked(kind, "pass", evidence)


def bad(kind: str, evidence: str) -> Checked:
    return Checked(kind, "fail", evidence)


def broken(kind: str, got: Result) -> Checked:
    return Checked(kind, "error", (got.err_text() or f"exit {got.code}")[:300])


def text_match(kind: str, label: str, value: str, p: Mapping[str, Any]) -> Checked:
    """`equals`, `contains`, `not_contains`, `regex` (all given must hold; case-sensitive)."""
    if "equals" in p and value != p["equals"]:
        return bad(kind, f"{label} is {value!r}, wanted {p['equals']!r}")
    if "contains" in p and str(p["contains"]) not in value:
        return bad(kind, f"{label} {value!r} lacks {p['contains']!r}")
    if "not_contains" in p and str(p["not_contains"]) in value:
        return bad(kind, f"{label} {value!r} still has {p['not_contains']!r}")
    if "regex" in p and not re.search(str(p["regex"]), value):
        return bad(kind, f"{label} {value!r} doesn't match /{p['regex']}/")
    return ok(kind, f"{label} {value!r}")


MATCH = frozenset({"equals", "contains", "not_contains", "regex"})

# --- front app, windows, running apps -------------------------------------------------------------

FRONT = (
    'tell application "System Events"\n  set p to first application process whose frontmost is true\n'
    '  set b to bundle identifier of p\n  set t to ""\n  try\n    set t to name of front window of p\n'
    "  end try\n  return b & linefeed & t\nend tell"
)


def parse_front(text: str) -> tuple[str, str]:
    bundle, _, title = text.partition("\n")
    return bundle.strip(), title.strip()


def frontmost_app(env: Env, p: Mapping[str, Any]) -> Checked:
    got = osa.run(env, FRONT)
    if not got.ok:
        return broken("frontmost_app", got)
    bundle, title = parse_front(got.text())
    if bundle != p["bundle_id"]:
        return bad("frontmost_app", f"front app is {bundle!r} (window {title!r}), wanted {p['bundle_id']!r}")
    return ok("frontmost_app", f"front app {bundle!r}, window {title!r}")


def window_title(env: Env, p: Mapping[str, Any]) -> Checked:
    got = osa.run(env, FRONT)
    if not got.ok:
        return broken("window_title", got)
    bundle, title = parse_front(got.text())
    return text_match("window_title", f"{bundle} front window title", title, p)


def app_running(env: Env, p: Mapping[str, Any]) -> Checked:
    got = osa.run(env, f"return application id {osa.quote(p['bundle_id'])} is running")
    if not got.ok:
        return broken("app_running", got)
    running, want = got.text() == "true", bool(p.get("running", True))
    verdict = ok if running == want else bad
    return verdict("app_running", f"{p['bundle_id']} running={running}")


# --- Finder, Calendar, Notes ----------------------------------------------------------------------

FINDER = (
    'tell application "Finder"\n  if (count of Finder windows) is 0 then return ""\n'
    "  return POSIX path of (target of front Finder window as alias)\nend tell"
)


def finder_path(env: Env, p: Mapping[str, Any]) -> Checked:
    got = osa.run(env, FINDER)
    if not got.ok:
        return broken("finder_path", got)
    path = got.text().rstrip("/")
    want = str(p["path"])
    if want.startswith("~/"):
        home = env.run(["/bin/sh", "-c", 'printf %s "$HOME"'], timeout=10)
        if not home.ok:
            return broken("finder_path", home)
        want = home.text() + want[1:]
    want = want.rstrip("/")
    return (ok if path == want else bad)("finder_path", f"front Finder window {path!r} (wanted {want!r})")


CAL_TEXTS = (
    'tell application "System Events" to tell process "Calendar"\n'
    "  set out to {}\n  repeat with e in (entire contents of front window)\n    try\n"
    '      if role of e is "AXStaticText" then set end of out to (value of e as text)\n    end try\n'
    "  end repeat\n  set AppleScript's text item delimiters to linefeed\n  return out as text\nend tell"
)
TODAY = ["/bin/date", "+%B %Y|%B %-d, %Y"]


def parse_calendar(texts: str, today: str) -> tuple[bool, str]:
    """`today` is `date`'s "Month YYYY|Month D, YYYY"; the view shows today when a header has either form."""
    month, _, day = today.partition("|")
    lines = [line.strip() for line in texts.splitlines() if line.strip()]
    for line in lines:
        if line in (day, month) or line.startswith(day):
            return True, line
    return False, "; ".join(lines[:6])


def calendar_shows_today(env: Env, _: Mapping[str, Any]) -> Checked:
    now = env.run(TODAY, timeout=10)
    texts = osa.run(env, CAL_TEXTS, timeout=60)
    if not now.ok:
        return broken("calendar_shows_today", now)
    if not texts.ok:
        return broken("calendar_shows_today", texts)
    shown, what = parse_calendar(texts.text(), now.text())
    return (ok if shown else bad)("calendar_shows_today", f"Calendar shows {what!r} (today {now.text()!r})")


def notes_note(env: Env, p: Mapping[str, Any]) -> Checked:
    title = osa.quote(str(p["title"]))
    got = osa.run(
        env,
        f'tell application "Notes"\n  set found to (every note whose name is {title})\n'
        '  if (count of found) is 0 then return "<none>"\n'
        "  return plaintext of item 1 of found\nend tell",
    )
    if not got.ok:
        return broken("notes_note", got)
    body = got.text()
    if body == "<none>":
        return bad("notes_note", f"no note titled {p['title']!r}")
    rest = {k: v for k, v in p.items() if k in MATCH}
    return text_match("notes_note", f"note {p['title']!r} text", body, rest)


def _registry() -> dict[str, tuple[frozenset[str], CheckFn]]:
    from hclive import checks_mac, checks_web

    return {
        "frontmost_app": (frozenset({"bundle_id"}), frontmost_app),
        "window_title": (MATCH, window_title),
        "app_running": (frozenset({"bundle_id", "running"}), app_running),
        "finder_path": (frozenset({"path"}), finder_path),
        "calendar_shows_today": (frozenset(), calendar_shows_today),
        "notes_note": (frozenset({"title"}) | MATCH, notes_note),
        **checks_web.CHECKS,
        **checks_mac.CHECKS,
    }


def _run_registry() -> dict[str, tuple[frozenset[str], Callable[[Any, Mapping[str, Any]], Checked]]]:
    from hclive import checks_run

    return checks_run.CHECKS


CHECKS = _registry()
RUN_CHECKS = _run_registry()  # read the run's output and steps log (hclive.checks_run), not the screen
KINDS = {name: keys for name, (keys, _) in {**CHECKS, **RUN_CHECKS}.items()}


def run_check(
    env: Env,
    kind: str,
    params: Mapping[str, Any],
    captured: Mapping[str, str],
    outcome: Any = None,
) -> Checked:
    """Never raises: a crash or a bad parameter is an `error` with its reason. `outcome` is the run's
    hclive.checks_run.Outcome (None for `hc-live check`, where run checks can't read anything)."""
    try:
        if kind in RUN_CHECKS:
            if outcome is None:
                return Checked(kind, "error", "no run to read (run checks need `hc-live run`)")
            return RUN_CHECKS[kind][1](outcome, substitute(params, captured))
        return CHECKS[kind][1](env, substitute(params, captured))
    except Exception as exc:
        return Checked(kind, "error", f"{type(exc).__name__}: {exc}"[:300])
