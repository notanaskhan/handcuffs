"""Gate-ticket key wiring (F037, ADR 0003/0009): one TicketKeys per brain, three handles out of it.

`provider` is the server's hello key provider (called once per authenticated session; the server passes the
hex into hello_ok and keeps nothing). `on_session` forgets the key on disconnect. `issuer` goes to the
dispatcher, the only caller of `issue`. The CLI builds this through hc.session because plan.md 2.1 lets
the CLI import session, server and agents only; the server never imports safety.
"""

from collections.abc import Callable
from dataclasses import dataclass

from hc.safety.tickets import TicketIssuer, TicketKeys


@dataclass(frozen=True, slots=True)
class TicketWiring:
    provider: Callable[[], str]
    on_session: Callable[[object], None]
    issuer: TicketIssuer

    def __repr__(self) -> str:
        return "TicketWiring(<redacted>)"


def ticket_wiring() -> TicketWiring:
    keys = TicketKeys()
    return TicketWiring(provider=keys.new_session, on_session=keys.on_session, issuer=keys.issuer())
