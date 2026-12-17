"""Fixed texts for Live arming (F036, ADR 0030). Nothing from the client or the screen is ever printed: a
refusal reason from the wire only selects one of these lines. Names are the brain's own, escaped with
`safe_text`.
Every refusal line ends "Rehearsing instead.": after it the run continues in Rehearsal (US-6).
"""

from typing import Final

from hc.core.printable import safe_text
from hc.session import tap_watch
from hc.session.run_text import who

PHRASE: Final = "go live"
PHRASE_MAX_BYTES: Final = 64

LIVE_NEEDS_TTY: Final = "hc: --live needs you to type the phrase at a terminal. Rehearsing instead."
LIVE_WRONG_PHRASE: Final = "hc: that isn't the phrase, so nothing will be posted. Rehearsing instead."
LIVE_SECURE_INPUT: Final = (
    "hc: Live needs the stop gesture (Esc twice), but another app has secure keyboard entry on (a password "
    "field or Terminal's Secure Keyboard Entry), so Esc can't be seen. Turn it off and start a new session. "
    "Rehearsing instead."
)
LIVE_NOT_TRUSTED: Final = (
    "hc: Live needs Accessibility for the app that runs hc (System Settings > Privacy & Security > "
    "Accessibility). Rehearsing instead."
)
LIVE_UNAVAILABLE: Final = "hc: the client couldn't go Live for this session. Rehearsing instead."
LIVE_NO_ANSWER: Final = "hc: the client didn't confirm Live in time. Rehearsing instead."

# A refusal reason (the client's ArmRefusal enum or the exchange's own) -> the line printed. "stopped" is not
# here: it is decided by the run's stop switch (see live_arm.refusal_text).
REFUSAL_TEXT: Final[dict[str, str]] = {
    "stop_tap_unhealthy": tap_watch.TAP_UNHEALTHY,
    "secure_input": LIVE_SECURE_INPUT,
    "not_trusted": LIVE_NOT_TRUSTED,
    "unavailable": LIVE_UNAVAILABLE,
    "peer_unsupported": LIVE_UNAVAILABLE,
    "busy": LIVE_UNAVAILABLE,
    "timeout": LIVE_NO_ANSWER,
    "send_failed": LIVE_NO_ANSWER,
}


def prompt(agent: str, app: str) -> str:
    return (f"hc: Live lets {safe_text(agent, 40)} post real input to {safe_text(app, 40)}. "
            f'Esc twice stops it. Type "{PHRASE}" to continue, anything else rehearses: ')  # fmt: skip


def header(agent: str, app: str, private: bool = False) -> str:
    """The Live run header (only after the client confirmed `armed`). Honest: F049 sends the first act."""
    only = f"Private: only {safe_text(app, 40)} · " if private else ""
    return (f"hc run · Live (armed): this build still posts nothing, acts wait for F049 · Esc twice stops · "
            f"{only}{who(agent, app)}")  # fmt: skip


def accepted(line: str) -> bool:
    """The typed line is the phrase: surrounding whitespace stripped, then compared casefolded, exactly."""
    return line.strip().casefold() == PHRASE
