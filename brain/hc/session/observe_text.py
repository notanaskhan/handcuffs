"""Fixed messages and exit codes of `hc observe` (F029). Nothing here echoes screen text; user-supplied app
text is escaped with `safe_text`, and app names in reach lines are the brain's own (known-apps table or a
pattern-checked bundle id), never the client's.

Exit codes: 0 ok · 2 usage / unknown app / Reads off · 3 Accessibility not granted · 4 app not reachable ·
5 the client never connected (missing binary, exited early, no hello in 5 s) · 6 no observation (timeout or
disconnect) · 7 another brain is running (or the run directory is unsafe) · 15 stopped by a stop from the
client (F034; a lost client stays 6) · 130 interrupted.
"""

from hc.core.apps import known_apps
from hc.core.printable import safe_text

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_TRUSTED = 3
EXIT_UNREACHABLE = 4
EXIT_NO_CLIENT = 5
EXIT_NO_OBSERVATION = 6
EXIT_BRAIN_RUNNING = 7
EXIT_PRIVATE = 14  # Private mode refused a target or couldn't confirm its identity (F042)
EXIT_STOPPED = 15  # a stop from the client (gesture, button, lost permission; F034)
EXIT_INTERRUPTED = 130

# The client exits with this code, printing nothing, when it is not trusted for Accessibility
# (HCClient ClientExit.exitAccessibilityNotTrusted).
CLIENT_NOT_TRUSTED = 3
# F069 (ADR 0049): the client exits with this code after a `quit` Apple Event went through its session guard
# (ClientExit.quitEvent). It is a stop, reported as EXIT_STOPPED (15) and never as the brain's own exit 6
# (EXIT_NO_OBSERVATION), which only shares the number.
CLIENT_QUIT_EVENT = 6
CLIENT_QUIT = "hc: stopped (the client helper was asked to quit)."

USAGE = "usage: hc observe --app <name or bundle id> [--no-release-replay]"
GRANT_ACCESSIBILITY = (
    "hc: the client isn't allowed to use Accessibility. Open System Settings > Privacy & Security > "
    "Accessibility, turn on the app you run hc from (your terminal or editor), then run hc again."
)
READS_OFF = "hc: this agent's Reads label is off, so it may not observe apps."
CLIENT_MISSING = (
    "hc: the client helper (hc-client) wasn't found. Build it with `swift build` in app/, or set "
    "HC_CLIENT_PATH to its absolute path."
)
CLIENT_EXITED = "hc: the client helper stopped before it connected."
NO_HELLO = "hc: the client helper didn't connect within 5 seconds."
NO_OBSERVATION = "hc: no observation came back in time."
DISCONNECTED = "hc: the client helper disconnected before it sent an observation."
# F101 (ADR 0032): one run dir is one stop domain, so `hc run` never starts beside the menu-bar app's session.
APP_MAY_HOLD = "hc: if the menu-bar app is running, quit it or use it instead."
BRAIN_RUNNING = (
    "hc: another brain is already running (or its run directory isn't safe to use). Stop it and try again.\n"
    + APP_MAY_HOLD
)
INTERRUPTED = "hc: interrupted."
CLIENT_UNTRUSTED = (
    "hc: the client helper (hc-client) or its folder is not owned by you or can be changed by other users; "
    "fix its permissions (chmod go-w) before running hc again."
)

_REACH = {
    "not_running": "{app} is not running.",
    # F179 R7: a small window hugging a screen edge looks like a Stage Manager thumbnail (fail closed).
    "off_space": "{app} isn't reachable right now (another Space, minimized, several instances, "
    "or too small to tell).",
    "minimized": "{app}'s window is minimized.",
    "fullscreen": "{app} is in full screen on its own Space.",
    "off_stage": "{app}'s window isn't showing right now.",
}


def reach_line(code: str, app: str) -> str:
    """The fixed line for a reach code other than `ok`."""
    if code not in _REACH:
        raise ValueError("no line for this reach code")
    return _REACH[code].format(app=safe_text(app))


def private_refused(private: str, other: str) -> str:
    """Private mode (F042): an observe of any app but the private one; brain-side names, escaped."""
    return (f"hc: private mode: only {safe_text(private, 255)} may be read; {safe_text(other, 80)} was "
            "refused. Nothing was read.")  # fmt: skip


def private_unverified(app: str) -> str:
    """Private mode (F042): an observation whose process the client didn't verify (no pid) is never used."""
    return (f"hc: private mode: the client couldn't confirm which {safe_text(app, 80)} process it read, so "
            "nothing from it was used. Nothing was posted.")  # fmt: skip


def unknown_app(text: str) -> str:
    names = ", ".join(app.name for app in known_apps())
    return (f'hc: unknown app "{safe_text(text)}". Use a bundle id (like com.apple.TextEdit) or one of: '
            f"{names}.")  # fmt: skip
