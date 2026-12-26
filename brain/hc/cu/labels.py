"""vision-p2 (ADR 0076, design note § 10): the overlay label beside the agent's cursor while it acts, e.g.
"Housefly · Clicking". Fixed templates by member only: never a screen label, an app name or model text, so
injected page text can never be drawn at the cursor. At most LABEL_MAX characters."""

from hc.core.printable import safe_text

LABEL_MAX = 40
NAME_MAX = 16
DISPLAY_NAME = "Housefly"  # the built-in agent as the user sees it (the app's AgentName.defaultName)
BUILTIN_PROFILE = "cli"  # the built-in agent's profile name (agt_cli), never shown
PAUSED = "paused"  # not a member: the pause label
PAGE_WAIT = "page_wait"  # not a member: a map press waiting for its page (§ 10.6)
PHRASES = {
    "left_click": "Clicking", "double_click": "Clicking", "triple_click": "Clicking",
    "middle_click": "Clicking",
    "right_click": "Right-clicking", "left_click_drag": "Dragging", "mouse_move": "Pointing",
    "scroll": "Scrolling", "type": "Typing", "paste": "Typing", "key": "Pressing keys",
    "hold_key": "Pressing keys", "launch": "Opening an app", "open_url": "Opening a link",
    "spotlight": "Searching Spotlight", "space_left": "Switching Space", "space_right": "Switching Space",
    "media": "Controlling media", "window": "Arranging windows", "files": "Working with files",
    "calendar": "Checking the calendar", "reminders": "Checking reminders", "contacts": "Looking up contacts",
    PAUSED: "Paused", PAGE_WAIT: "Waiting for the page",
}  # fmt: skip


def shown_name(agent_name: str) -> str:
    """The agent's name as the cursor label shows it: the built-in profile as DISPLAY_NAME, else its own."""
    name = safe_text(" ".join(str(agent_name).split()), NAME_MAX) or "Agent"
    return DISPLAY_NAME if name == BUILTIN_PROFILE else name


def label(agent_name: str, member: str) -> str:
    """The cursor label for one step ("Housefly · Clicking")."""
    return f"{shown_name(agent_name)} · {PHRASES.get(member, 'Working')}"[:LABEL_MAX]
