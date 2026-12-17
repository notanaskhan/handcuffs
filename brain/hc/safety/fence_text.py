"""Fence-text stage (F047 Rev 4, spec S-10): typed text may not carry the fence tag or the marker word.

What the agent types can show up on screen and come back in a later observation. A `put` text, `keys`
combo or `pick` item whose ASCII skeleton (core.fold: look-alikes folded, case, spacing and punctuation
removed) holds the session's fence tag or the word "untrusted" could help forge a fence END line, so it is
denied, never confirmed: `deny.fence_text`. Best effort, per action: text split across actions, or
transformed (reversed, spelled out), is not caught; the fence and its bracket flattening are the real
defence. The skeleton is read as written and with literal \\uXXXX / \\U000XXXXX
escapes dropped, as the fence itself does. Without a tag in the context (`GateContext.fence_tag` is None)
only the word is checked. Over-matching ("run trusted" folds to "...untrusted...") is accepted: it only
ever denies. Runs right after hard-deny; the reason never carries the text.
"""

import re

from hc.core.action import Action, Verb
from hc.core.fold import skeleton
from hc.safety.gate import GateContext, Outcome, StageResult

FENCE_TEXT = "deny.fence_text"
_WORD = "untrusted"
_ESCAPE = re.compile(r"\\(?:u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8})")
_FIELDS = {Verb.PUT: "text", Verb.KEYS: "combo", Verb.PICK: "item"}
_ALLOW = StageResult(Outcome.ALLOW)


def carries_fence_text(text: str, tag: str | None) -> bool:
    for form in (text, _ESCAPE.sub("", text)):
        folded = skeleton(form)
        if _WORD in folded or (tag is not None and tag in folded):
            return True
    return False


class FenceTextStage:
    name = "fence_text"

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        field = _FIELDS.get(action.verb)
        if field is None:
            return _ALLOW
        value = action.args.get(field, "")
        if not isinstance(value, str) or carries_fence_text(value, ctx.fence_tag):
            return StageResult(Outcome.DENY, (FENCE_TEXT,), ("typed-fence-text",))
        return _ALLOW
