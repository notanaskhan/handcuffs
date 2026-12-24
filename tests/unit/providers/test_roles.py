"""ADR 0086: model roles. routing.toml [roles] maps fast / planner / recovery to models; today's files (only
[planner] model / cu_model) keep working with the defaults."""

from typing import Any

import pytest

from hc.providers.roles import FAST, PLANNER, RECOVERY, ModelRoles, parse_roles
from hc.providers.routing_config import parse_routing
from hc.providers.routing_file import RoutingError
from hc.session.planner_route import asked_reader, cu_provider


def planner(**extra: Any) -> dict[str, Any]:
    return {"provider": "anthropic", "model": "claude-sonnet-5-5", "acting": "vision", **extra}


def test_defaults_are_the_current_models() -> None:
    assert (FAST, PLANNER, RECOVERY) == ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6")
    roles = parse_routing({"planner": planner()}).roles
    assert roles == ModelRoles() and roles.escalate_after == 2
    assert roles.model("fast") == FAST and roles.model("recovery") == RECOVERY


def test_cu_model_still_sets_the_planner_role() -> None:
    assert parse_routing({"planner": planner(cu_model="claude-opus-5-5")}).roles.planner == "claude-opus-5-5"


def test_the_roles_table_wins_and_is_checked() -> None:
    got = parse_routing({"planner": planner(cu_model="claude-sonnet-5-5"),
                         "roles": {"planner": "claude-sonnet-5-6", "fast": "claude-haiku-4-5-20251001",
                                   "recovery": "claude-fable-5-2", "escalate_after": 3}}).roles  # fmt: skip
    assert got == ModelRoles("claude-haiku-4-5-20251001", "claude-sonnet-5-6", "claude-fable-5-2", 3)


@pytest.mark.parametrize("table", [
    {"pilot": "x"}, {"fast": 3}, {"fast": "has space"}, {"escalate_after": 0}, {"escalate_after": 6},
    {"escalate_after": True}, "not a table",
])  # fmt: skip
def test_bad_roles_tables_fail_at_start_up(table: Any) -> None:
    with pytest.raises(RoutingError) as err:
        parse_roles(table)
    assert "[roles]" in str(err.value) and "pilot" not in str(err.value) and "space" not in str(err.value)


def test_an_unknown_table_is_still_refused() -> None:
    with pytest.raises(RoutingError):
        parse_routing({"planner": planner(), "rolez": {}})


def test_the_route_builds_planner_and_recovery_providers_on_one_connection() -> None:
    config = parse_routing({"planner": planner(), "roles": {"escalate_after": 4}})
    route = config.route("planner")
    client = object()
    got = cu_provider(route, client=client, roles=config.roles)
    assert got.model == PLANNER and got.role == "planner" and got.escalate_after == 4
    assert got.recovery is not None and got.recovery.model == RECOVERY and got.recovery.role == "recovery"
    assert got.recovery._client is client and got.recovery._config.effort == "medium"
    assert got.recovery._config.base_url == got._config.base_url
    assert cu_provider(route, client=client).recovery is None  # no roles (old callers): no escalation


def test_the_asked_read_uses_the_fast_role() -> None:
    config = parse_routing({"planner": planner(), "roles": {"fast": "claude-haiku-4-5-20251001"}})
    reader = asked_reader(config.route("planner"), None, model=config.roles.fast)  # type: ignore[arg-type]
    assert reader.model == "claude-haiku-4-5-20251001"
    assert asked_reader(config.route("planner"), None).model == FAST  # type: ignore[arg-type]
