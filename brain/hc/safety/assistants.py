"""v0.2 (human 2026-12-24 voice suite D: "sending a prompt to an AI assistant is not a send that
needs asking. Sending messages to people is."). A send reading (Return, a Send button, a typed line
break) on a page of an AI assistant site just runs, with a note; every other card (money, delete,
grant, password, CAPTCHA, payment, unreadable facts) still applies.

The site is the host of the web page that holds the element this step touches, read by the client at
hit time from that page's own AXWebArea AXURL (protocol v1.19 `site`), not from an earlier screenshot:
a tab switch can't turn a prompt into an unconfirmed email. Only the vision path carries it
(CuView.policy_facts). Hosts match exactly; the list is short and edited here (docs/policy.md).
"""

import re
from typing import Any, Final

HOSTS: Final = frozenset({
    "chatgpt.com", "chat.openai.com", "claude.ai", "gemini.google.com", "copilot.microsoft.com",
    "www.perplexity.ai", "perplexity.ai",
})  # fmt: skip
NOTE_RULE: Final = "always_confirm.send_assistant"
# Security pass HIGH 2: these sites also message people (invites, share by email, group chats). A control
# or field named like that, or anything in a dialog, sheet or popover (or an unknown container), keeps its
# card.
PEOPLE_WORDS: Final = frozenset({
    "invite", "share", "email", "mail", "group", "members", "member", "publish", "post", "people", "contact",
    "contacts", "team", "workspace", "link",
})  # fmt: skip
_WORD = re.compile(r"[a-z]+")


def assistant_site(resolver: object) -> bool:
    """The step's element is an AI assistant's own prompt box or Send button in its plain page: an exact host
    match, a plain-window container, and no people word in its name. False on any doubt."""
    facts = getattr(resolver, "policy_facts", None)
    if not callable(facts):
        return False
    try:
        site = facts().get("site")
    except Exception:
        return False
    if not isinstance(site, str) or site not in HOSTS:
        return False
    info: Any = getattr(resolver, "focus", None) or getattr(resolver, "target", None)
    if info is None or getattr(info, "context", None) != "none" or getattr(info, "in_web", None) is not True:
        return False
    words: set[str] = set()
    for text in (getattr(info, "label", None), getattr(info, "near", None)):
        if isinstance(text, str):
            words.update(_WORD.findall(text.casefold()))
    return words.isdisjoint(PEOPLE_WORDS)
