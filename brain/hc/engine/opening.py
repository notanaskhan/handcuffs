"""Release 2 item 2 (general agent § 6, ADR 0086): the opening clause at the head of what the user is saying.

"Open YouTube and search for lo-fi and play the first one": while the user is still speaking, only the
opening part may run ("only open apps, tabs and pages; no typing, sending or changing anything until the
request is complete"). `lead(text)` reads that part from a partial transcript:

    [please | can you | could you ...] (open | launch | start | go to | switch to | bring up | pull up |
    navigate to | take me to) <name of 1-4 words> [(and | then | and then | after that | , ) <the rest>]

- `closed` is True when more words follow a joining word: the user has moved on, so the name can't grow.
  A clause at the end of a partial is not closed ("open Spot" may become "open Spotify").
- `site` is the name as a host when it is one ("github.com", "github dot com"): its front page only.
- Never a position, a pronoun or a list word ("open the first one", "open it", "open that link"): those
  press something on the page (hc.engine.resolve), which waits for the final transcript.
- Never a name holding a hold or stop word (no, not, stop, cancel, wait, ...): nothing opens on those.

Pure; no app or site names: what the name means is decided by the gate (an installed app by its exact name)
or the planner (anything else), never by a list here.
"""

import re
from dataclasses import dataclass
from typing import Final

from hc.engine import resolve

OPEN_VERBS: Final = (r"open(?: up)?|launch|start|go to|switch to|bring up|pull up|navigate to|take me to|"
                     r"fire up|load")  # fmt: skip
JOINS: Final = r"(?:,\s*)?(?:and then|and|then|after that|also)\b|[,;]"
LEAD_IN: Final = re.compile(r"^(?:(?:hey|ok|okay)[\s,]+)?(?:atlas|housefly)\b[\s,.:]*|"
                            r"^(?:please|can you|could you|would you|now|just|ok|okay|so)[\s,]+",
                            re.IGNORECASE)  # fmt: skip
NAME_WORDS: Final = 4
HOLDS: Final = frozenset({"no", "not", "don't", "dont", "stop", "cancel", "wait", "pause", "never", "undo",
                          "quit", "close"})  # fmt: skip
PAGE_WORDS: Final = frozenset({"it", "that", "this", "one", "them", "first", "second", "third", "last",
                               "next", "previous", "link", "result", "results", "option", "button", "item",
                               "tab", "tabs", "window", "new", "file", "folder", "email",
                               "message"})  # fmt: skip
NAME_CHARS: Final = re.compile(r"[\w .'&+-]+")
HOST: Final = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")


@dataclass(frozen=True, slots=True)
class Lead:
    clause: str  # the opening clause as said ("open YouTube")
    name: str  # what to open ("YouTube"), the user's casing
    closed: bool  # more words follow a joining word: the name is complete
    rest: str  # what follows the joining word ("" when nothing does)
    site: str | None = None  # the name as a host ("github.com"), else None


def lead(text: str) -> Lead | None:
    if not isinstance(text, str) or not text.strip() or len(text) > 400:
        return None
    said = " ".join(text.split())
    for _ in range(3):
        said = LEAD_IN.sub("", said, count=1).strip()
    m = re.match(rf"({OPEN_VERBS})\s+(.+)$", said, re.IGNORECASE)
    if m is None:
        return None
    after = m.group(2)
    join = re.search(rf"\s*(?:{JOINS})\s*", after, re.IGNORECASE)
    name = (after[: join.start()] if join else after).strip().rstrip(".!?").strip()
    rest = after[join.end() :].strip() if join else ""
    if not _name_ok(name):
        return None
    clause = f"{m.group(1)} {name}"
    reflex = resolve.heard(clause)
    if reflex is not None and reflex.kind != "press":
        return None  # a position, an extreme, "that": a press on the page
    return Lead(clause=clause, name=name, closed=bool(rest), rest=rest, site=_host(name))


def _name_ok(name: str) -> bool:
    words = re.findall(r"[^\W_]+(?:'[^\W_]+)?", name.casefold())
    if not words or not NAME_CHARS.fullmatch(name) or len(name.split()) > NAME_WORDS:
        return False
    if any(w in HOLDS for w in words):
        return False
    return not any(w in PAGE_WORDS for w in words)


def _host(name: str) -> str | None:
    host = re.sub(r"\s+dot\s+", ".", name.casefold()).replace(" ", "")
    return host if HOST.fullmatch(host) and "." in host else None
