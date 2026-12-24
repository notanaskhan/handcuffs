"""F102 hc.session.voice_support (contract Rev 3 S3/S4, Rev 3.1): the wire side of push-to-talk for app trees.

- `voice_route()`: the [stt] route read once at tree start: on_device / not_on_device / unavailable (no file,
  malformed, unknown job: fail closed, never on-device);
- `listen_message`: a v1.7 `listen` from the session agent;
- `client_voice`: the Router's handler: `listen_status` and `transcript` from `agt_session` only;
- `pool_issued` / `warm_pool`: a route is held only when every client in its pool was issued by the pool; the
  warm goes planner first, then decisions.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from hc.core.ids import AgentId
from hc.core.owned_file import FileAccess
from hc.providers.pool import ClientPool
from hc.providers.routing import load_routing
from hc.providers.routing_config import RoutingError, parse_routing
from hc.session import voice_support as vs
from hc.wire import codec
from unit.providers.pool_helpers import router

UTT = "utt_K3m9Q2x7Z1b5N8c4V6d0"
PLANNER = {"provider": "ollama", "model": "m", "base_url": "http://localhost:11434/v1"}


def loader(data: dict[str, Any] | Exception) -> Any:
    def load() -> Any:
        if isinstance(data, Exception):
            raise data
        return parse_routing(data)

    return load


@pytest.mark.parametrize(
    ("data", "expected"),
    [({"planner": PLANNER}, "on_device"),  # Rev 3.1: no [stt] table -> parse_routing's on_device default
     ({"planner": PLANNER, "stt": {"provider": "on_device"}}, "on_device"),
     ({"planner": PLANNER, "stt": {"provider": "openai", "model": "whisper-1"}}, "not_on_device"),
     ({"planner": PLANNER, "stt": {"provider": "whisper_cpp", "model": "base.en"}},
      "not_on_device"),
     ({"stt": {"provider": "on_device"}}, "unavailable"),  # no [planner]: RoutingError
     ({"planner": PLANNER, "mystery": {}}, "unavailable"),
     (RoutingError("hc: no routing config"), "unavailable"),
     (OSError("gone"), "unavailable"),
     (ValueError("bad"), "unavailable")],
)  # fmt: skip
def test_voice_route(data: Any, expected: str) -> None:
    assert vs.voice_route(loader(data)) == expected


def test_a_missing_routing_file_is_unavailable(tmp_path: Path) -> None:  # Rev 3.1 wording fix
    path = tmp_path / "handcuffs" / "routing.toml"
    path.parent.mkdir(mode=0o700)
    assert vs.voice_route(lambda: load_routing(path, access=FileAccess())) == "unavailable"


def test_listen_message_round_trips_on_the_wire() -> None:
    message = vs.listen_message(UTT, "start", ts_ns=5)
    assert message.agent == "agt_session" and message.type == "listen"
    assert message.body.utterance_id == UTT and message.body.op == "start"
    assert codec.parse(codec.dump(message)) == message


def test_client_voice_takes_status_and_transcript_from_the_session_agent_only() -> None:
    seen: list[tuple[Any, ...]] = []
    handle = vs.client_voice(status=lambda *a: seen.append(("status", *a)),
                             transcript=lambda *a: seen.append(("transcript", *a)))  # fmt: skip

    def msg(kind: str, body: dict[str, Any], agent: str = "agt_session") -> Any:
        return codec.parse(json.dumps({"v": 1, "id": "msg_0001abcd", "type": kind, "agent": agent,
                                       "ts_ns": 1, "body": body}))  # fmt: skip

    handle(msg("listen_status", {"utterance_id": UTT, "state": "refused", "reason": "busy",
                                  "echo": None}))  # fmt: skip
    handle(msg("transcript", {"utterance_id": UTT, "is_final": True, "text": "hi", "confidence_pct": None,
                              "audio_end_us": 10}))  # fmt: skip
    handle(msg("heartbeat", {"seq": 1, "tap": None}))
    assert seen == [("status", UTT, "refused", "busy", None), ("transcript", UTT, True, "hi")]


def test_client_voice_ignores_other_message_types() -> None:
    seen: list[Any] = []
    handle = vs.client_voice(status=lambda *a: seen.append(a), transcript=lambda *a: seen.append(a))
    assert vs.is_voice(object()) is False
    handle(object())
    assert seen == []


class Route:
    def __init__(self, pool: Any) -> None:
        self.pool = pool


@pytest.mark.asyncio
async def test_pool_issued_and_warm_order(short_tmp: Path) -> None:
    pool = ClientPool(clock=__import__("hc.core.clock", fromlist=["FakeClock"]).FakeClock(),
                      _uds=str(short_tmp / "none.sock"))  # fmt: skip
    router(pool)
    assert vs.pool_issued(Route(pool)) and vs.pool_issued(Route(None))
    warmed: list[str] = []

    class SpyPool:
        def clients(self) -> tuple[Any, ...]:
            return ()

        def warm(self, job: str, **kw: Any) -> None:
            warmed.append(job)
            assert kw["agent"] == AgentId("agt_cli") and kw["app"] == "com.apple.Notes"

    vs.warm_pool(Route(SpyPool()), agent=AgentId("agt_cli"), app="com.apple.Notes", timing=None)
    assert warmed == ["planner", "decisions"]
    vs.warm_pool(Route(None), agent=AgentId("agt_cli"), app="com.apple.Notes", timing=None)  # no pool: no-op
    await pool.aclose()


def test_a_hand_built_client_is_not_issued() -> None:
    import httpx

    class Pool:
        def clients(self) -> tuple[Any, ...]:
            return (httpx.AsyncClient(trust_env=False, follow_redirects=False),)

    assert vs.pool_issued(Route(Pool())) is False
