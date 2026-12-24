"""vision-core: the postings of one parsed action (`parts`) and the fence-tag check over every string it
carries (`carries_fence`). Split from hc.cu.calls (size)."""

import dataclasses

from hc.cu.actions import CuAction
from hc.safety.fence_text import carries_fence_text


def carries_fence(cu: CuAction, tags: tuple[str, ...]) -> bool:
    """Security pass MEDIUM 2: every string a step carries (typed text, a URL, a Spotlight query) is read for
    the session's and an early opening's fence tags and the marker word, folded like the gate's fence-text
    stage (which reads only typed text and combos)."""
    texts = [t for t in (cu.text, cu.url) if t]
    if cu.files is not None:  # ADR 0079: a path or a new name could carry the tag too
        texts += [t for t in (*cu.files.paths, cu.files.dest, cu.files.name) if t]
    if cu.integration is not None:  # ADR 0085: a title, note or name could carry it too
        texts += cu.integration.texts()
    return any(carries_fence_text(t, tag) for t in texts for tag in tags)


def parts(cu: CuAction) -> list[tuple[CuAction, str | None]]:
    """The postings of one action. 2026-12-23 (live: `type "https://www.youtube.com\n"` in the address bar
    asked as a send): a `type` ending in one line break is the text, then a Return key, so the Return is
    judged on the focused field like any Return (search box, address bar: runs; a chat box: the send card)."""
    text = cu.text
    if cu.name == "type" and text and text[-1] in "\r\n":
        body = text.rstrip("\r\n")
        if body and "\n" not in body and "\r" not in body and len(text) - len(body) <= 2:
            enter = dataclasses.replace(cu, name="key", text=None, combos=("return",))
            return [(dataclasses.replace(cu, text=body), None), (enter, "return")]
    return [(cu, combo) for combo in (cu.combos or (None,))]
