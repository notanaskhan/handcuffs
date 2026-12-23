"""The computer use toolset's key names (xdotool style: "Return", "ctrl+s", "super+shift+t") to our combo
grammar (`^[a-z0-9+]{1,40}$`, the one the gate's classifier and the client's KeyCombo read).

Modifiers become `cmd` / `shift` / `alt` / `ctrl` (`super`, `command`, `meta` and `win` are cmd on a Mac). One
upper-case letter adds `shift`. A space-separated `text` is a sequence: each part is its own combo, gated and
posted in order. Anything we can't name is None: the loop answers the block `is_error` and posts nothing.
"""

import re

MODIFIERS = {"ctrl": "ctrl", "control": "ctrl", "shift": "shift", "alt": "alt", "option": "alt", "opt": "alt",
             "super": "cmd", "cmd": "cmd", "command": "cmd", "meta": "cmd", "win": "cmd"}  # fmt: skip
NAMED = {
    "return": "return", "enter": "return", "kp_enter": "return", "escape": "escape", "esc": "escape",
    "tab": "tab", "space": "space", "backspace": "delete", "delete": "forwarddelete",
    "up": "up", "down": "down", "left": "left", "right": "right", "home": "home", "end": "end",
    "page_up": "pageup", "pageup": "pageup", "prior": "pageup", "page_down": "pagedown",
    "pagedown": "pagedown", "next": "pagedown",
    **{f"f{n}": f"f{n}" for n in range(1, 13)},
}  # fmt: skip
ORDER = ("cmd", "ctrl", "alt", "shift")
COMBO = re.compile(r"[a-z0-9+]{1,40}")
MAX_PARTS = 8


def combo(text: str) -> str | None:
    """One xdotool chord as our combo, or None."""
    if not isinstance(text, str) or not text or len(text) > 60:
        return None
    parts = text.split("+")
    if any(not p for p in parts):
        return None
    mods: set[str] = set()
    for name in parts[:-1]:
        mod = MODIFIERS.get(name.casefold())
        if mod is None or mod in mods:
            return None
        mods.add(mod)
    last = parts[-1]
    key = NAMED.get(last.casefold())
    if key is None and len(last) == 1 and last.isascii() and last.isalnum():
        key = last.casefold()
        if last.isupper():
            mods.add("shift")
    if key is None:
        return None
    out = "+".join([*(m for m in ORDER if m in mods), key])
    return out if COMBO.fullmatch(out) else None


def sequence(text: str) -> tuple[str, ...] | None:
    """A space-separated sequence of chords, each mapped; None if any part can't be."""
    if not isinstance(text, str):
        return None
    parts = text.split()
    if not parts or len(parts) > MAX_PARTS:
        return None
    combos = tuple(combo(p) for p in parts)
    return None if any(c is None for c in combos) else combos  # type: ignore[return-value]


def modifiers(text: object) -> tuple[str, ...] | None:
    """A click's or scroll's optional `text` ("shift", "ctrl+shift"): our modifier names, () for none, None
    when a name isn't a modifier."""
    if text is None:
        return ()
    if not isinstance(text, str) or not text or len(text) > 40:
        return None
    names = [MODIFIERS.get(p.casefold()) for p in text.split("+")]
    if any(n is None for n in names):
        return None
    return tuple(m for m in ORDER if m in names)
