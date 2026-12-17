"""F037 guardrail: only hc.safety.tickets touches the ticket key; issue/confirmed have one caller each."""

from pathlib import Path

import pytest

from guardrails.ticket_keys import violations

ROOT = Path(__file__).parents[2]


def test_real_tree_is_clean() -> None:
    assert violations(ROOT / "brain/hc") == []


def plant(tmp_path: Path, rel: str, source: str) -> list[str]:
    path = tmp_path / "hc" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    return violations(tmp_path / "hc")


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("act/dispatcher.py", "from hc.safety.tickets import TicketKeys\n"),
        ("cli.py", "def f(k):\n    return k.new_session()\n"),
        ("server/server.py", "from hc.safety import tickets\nk = tickets.TicketKeys()\n"),
        ("observe/x.py", "def f(k):\n    return k._key\n"),
        ("act/dispatcher.py", "def f(k, d):\n    return k._mint(d)\n"),
        ("server/server.py", "from hc.wire.session import HelloOkBody\nHelloOkBody(ticket_key='x')\n"),
        ("session/x.py", "from hc.server.hello import hello_ok\nhello_ok('k', 1)\n"),
        ("session/x.py", "def f(i, d, a):\n    return i.issue(d, a)\n"),
        ("act/observe.py", "def f(i, d, a):\n    return getattr(i, 'issue')(d, a)\n"),
        ("session/other.py", "from hc.safety.tickets import confirmed\n"),
        ("act/dispatcher.py", "from hc.safety import tickets\ntickets.confirmed(1, 2, 3)\n"),
        ("session/x.py", "from hc.safety import ledger\n"),
        ("act/x.py", "import hc.safety.ledger\n"),
        ("server/server.py", "def f(ticket_key):\n    return ticket_key\n"),
        # Security review: forging the private capability or reaching the mint by name.
        ("session/confirm.py", "from hc.safety import tickets\nx = tickets._TOKEN\n"),
        ("session/x.py", "from hc.safety.tickets import _TOKEN\n"),
        ("session/x.py", "from hc.safety.tickets import _MINT_TOKEN as t\n"),
        ("act/dispatcher.py", "from hc.safety import tickets\nt = tickets._MINT_TOKEN\n"),
        (
            "session/confirm.py",
            "from hc.safety import tickets as t\nt.ConfirmedDecision(1, 2, _token=None)\n",
        ),
        ("session/x.py", "from hc.safety.tickets import ConfirmedDecision\nConfirmedDecision(1, 2)\n"),
        ("act/dispatcher.py", "from hc.safety.tickets import GateTicket\nGateTicket('act', 'a', b'', 't')\n"),
        ("act/dispatcher.py", "from hc.safety import tickets\ntickets.TicketIssuer(1)\n"),
        ("act/dispatcher.py", "def f(i, d, a):\n    return getattr(i, 'issue')(d, a)\n"),
        ("session/confirm.py", "from hc.safety import tickets\nvars(tickets)['confirmed'](1, 2, 3)\n"),
        ("session/confirm.py", "from hc.safety import tickets\ngetattr(tickets, '_TOKEN')\n"),
        ("act/x.py", "import operator\noperator.methodcaller('issue', 1, 2)\n"),
        ("act/x.py", "from operator import methodcaller\nmethodcaller('confirmed')\n"),
        ("session/x.py", "from hc.safety.tickets import approve\napprove(1, 2)\n"),
        ("act/dispatcher.py", "def f(w):\n    return w.rotate_key()\n"),
        ("session/x.py", "from hc.session.tickets_wiring import TicketWiring\n"),
        ("server/server.py", "def f(w):\n    return getattr(w, 'rotate_key')\n"),
        # Re-check: reflection on hc.safety.tickets names outside tickets.py.
        ("session/x.py", "from hc.safety.tickets import ConfirmedDecision as C\nc = C.__new__(C)\n"),
        ("act/x.py", "from hc.safety import tickets\ng = tickets.confirmed.__globals__\n"),
        ("act/x.py", "import operator\nfrom hc.safety import tickets\noperator.attrgetter('x')(tickets)\n"),
        ("session/x.py", "from operator import attrgetter\nfrom hc.safety.tickets import TicketError\n"),
        ("act/x.py", "from hc.safety import tickets\ntickets.__getattribute__('x')\n"),
        ("act/x.py", "import hc.safety.tickets as t\nobject.__new__(t.GateTicket)\n"),
        # Split: the confirmed-decision registry is reachable only through hc.safety.tickets.
        ("session/x.py", "from hc.safety import ticket_registry\n"),
        ("act/dispatcher.py", "import hc.safety.ticket_registry\n"),
        ("safety/gate.py", "from hc.safety.ticket_registry import lookup\n"),
    ],
)
def test_planted_violations_are_caught(tmp_path: Path, rel: str, source: str) -> None:
    assert plant(tmp_path, rel, source)


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("safety/tickets.py", "class TicketKeys:\n    def new_session(self):\n        return self._key\n"),
        ("session/tickets_wiring.py", "from hc.safety.tickets import TicketKeys\nTicketKeys().new_session\n"),
        ("server/server.py", "from hc.server.hello import hello_ok\nhello_ok(k(), 1)\n"),
        ("act/dispatcher.py", "def f(i, d, a):\n    return i.issue(d, a)\n"),
        ("session/confirm.py", "from hc.safety.tickets import confirmed\nconfirmed(1, 2, 3)\n"),
        ("act/k.py", "class K:\n    def __new__(cls):\n        return object.__new__(cls)\n"),
        ("session/confirm.py", "from hc.safety.tickets import approve\napprove(1, 2)\n"),
        (
            "cli/serve.py",
            "from hc.session.tickets_wiring import TicketWiring\n"
            "def f(w: TicketWiring):\n    return w.rotate_key\n",
        ),
        ("safety/tickets.py", "_TOKEN = object()\nclass GateTicket: ...\nGateTicket(_token=_TOKEN)\n"),
        ("safety/gate.py", "from hc.safety import ledger\n"),
        ("safety/tickets.py", "from hc.safety import ticket_registry\n"),
        ("core/claims.py", "def _key(x):\n    return x\n"),
    ],
)
def test_allowed_uses_pass(tmp_path: Path, rel: str, source: str) -> None:
    assert plant(tmp_path, rel, source) == []
