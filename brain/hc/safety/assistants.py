"""v0.2 (human 2026-12-24 voice suite D: "sending a prompt to an AI assistant is not a send that
needs asking. Sending messages to people is."). A send reading (Return, a Send button, a typed line
break) on a page of an AI assistant site just runs, with a note; every other card (money, delete,
grant, password, CAPTCHA, payment, unreadable facts) still applies.

The site is the host of the web page that holds the element this step touches, read by the client at
hit time from that page's own AXWebArea AXURL (protocol v1.19 `site`), not from an earlier screenshot:
a tab switch can't turn a prompt into an unconfirmed email. Only the vision path carries it
(CuView.policy_facts). Hosts match exactly; the list is short and edited here (docs/policy.md).
"""

from typing import Final

HOSTS: Final = frozenset({
    "chatgpt.com", "chat.openai.com", "claude.ai", "gemini.google.com", "copilot.microsoft.com",
    "www.perplexity.ai", "perplexity.ai",
})  # fmt: skip
NOTE_RULE: Final = "always_confirm.send_assistant"


def assistant_site(resolver: object) -> bool:
    """The step's page is an AI assistant's (exact host match); False on any doubt."""
    facts = getattr(resolver, "policy_facts", None)
    if not callable(facts):
        return False
    try:
        site = facts().get("site")
    except Exception:
        return False
    return isinstance(site, str) and site in HOSTS
