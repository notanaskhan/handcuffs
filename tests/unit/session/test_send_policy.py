"""Human 2026-12-25: routing.toml [planner] sends = "never_ask": every send runs without a card through the
whole gate (the strict send floors and every other card still ask); the default keeps the shipped rules."""

import pytest

from hc.providers.routing_config import RoutingError, parse_routing
from hc.safety.gate import Outcome
from hc.safety.stages import default_stages
from hc.session.send_policy import send_rules
from unit.safety.smooth_support import button, field, keys, tap

NEVER = default_stages(send_rules(True))
TERMINAL = "com.apple.Terminal"


def test_the_default_keeps_the_shipped_rules() -> None:
    assert send_rules(False) is None
    assert tap(button("Send")).outcome is Outcome.CONFIRM_MUST  # shipped: a send asks


@pytest.mark.parametrize("label", ["Send", "Reply", "Post", "Envoyer", "Senden", "Submit"])
def test_never_ask_sends_run(label: str) -> None:
    assert tap(button(label), stages=NEVER).outcome is not Outcome.CONFIRM_MUST


def test_never_ask_a_return_in_a_message_field_runs() -> None:
    assert keys("return", field("Message"), stages=NEVER).outcome is not Outcome.CONFIRM_MUST


def test_never_ask_still_asks_for_money_and_terminal_commands() -> None:
    assert tap(button("Pay $20"), stages=NEVER).outcome is Outcome.CONFIRM_MUST
    assert keys("ctrl+m", field("shell"), bundle=TERMINAL, stages=NEVER).outcome is Outcome.CONFIRM_MUST


def test_routing_config_accepts_only_ask_or_never_ask() -> None:
    base = {"provider": "anthropic", "model": "claude-sonnet-5-6"}
    assert parse_routing({"planner": {**base, "sends": "never_ask"}}).route("planner").sends == "never_ask"
    assert parse_routing({"planner": base}).route("planner").sends == "ask"
    with pytest.raises(RoutingError):
        parse_routing({"planner": {**base, "sends": "sometimes"}})
