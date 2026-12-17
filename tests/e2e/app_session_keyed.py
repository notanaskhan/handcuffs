"""F107 test-only parts of the app-session wrapper (docs/sprints/F107.md step 3, Rev 2 R8/R9): the planner is the
REAL Anthropic adapter, reading its key from this process's environment as `hc session` does, over an
`httpx.MockTransport` (offline). The transport records only whether the key it was sent equals the env value,
never the value. Modes:
  keyed-401  - the provider answers 401 and echoes the key in its body (F087's worst case)
  keyed-200  - the provider answers a one-step plan
  keyed-leak - like keyed-401, but the wrapper writes the key to the brain's stderr (the scan's negative control)
"""

import os
from typing import Any

import httpx

from hc.core.clock import FakeClock
from hc.providers.anthropic import AnthropicConfig, AnthropicProvider
from hc.providers.pool import ClientPool

ENV = "HC_ANTHROPIC_KEY"


def _event(kind: str, data: str) -> bytes:
    return f"event: {kind}\ndata: {data}\n\n".encode()


PLAN = b"".join([
    _event("message_start", '{"type": "message_start", "message": {"id": "msg_f107", "type": "message", '
           '"role": "assistant", "content": [], "model": "claude-test", "stop_reason": null, '
           '"stop_sequence": null, "usage": {"input_tokens": 3, "output_tokens": 1}}}'),
    _event("content_block_start", '{"type": "content_block_start", "index": 0, '
           '"content_block": {"type": "text", "text": ""}}'),
    _event("content_block_delta", '{"type": "content_block_delta", "index": 0, '
           '"delta": {"type": "text_delta", "text": "tap e1\\n"}}'),
    _event("content_block_stop", '{"type": "content_block_stop", "index": 0}'),
    _event("message_delta", '{"type": "message_delta", "delta": {"stop_reason": "end_turn", '
           '"stop_sequence": null}, "usage": {"output_tokens": 5}}'),
    _event("message_stop", '{"type": "message_stop"}'),
])  # fmt: skip


def provider(mode: str, report: dict[str, Any]) -> AnthropicProvider:
    report["requests"] = 0
    report["key_matched"] = 0

    def respond(request: httpx.Request) -> httpx.Response:
        report["requests"] += 1
        if request.headers.get("x-api-key") == os.environ.get(ENV):
            report["key_matched"] += 1
        if mode == "keyed-200":
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=PLAN)
        key = request.headers.get("x-api-key", "")
        body = f'{{"type": "error", "error": {{"type": "authentication_error", "message": "bad key {key}"}}}}'
        return httpx.Response(401, headers={"content-type": "application/json", "x-echo": key}, content=body)

    client = ClientPool.register_for_tests(
        httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False))
    config = AnthropicConfig(base_url="https://api.anthropic.com", key_env=ENV)
    return AnthropicProvider(config, clock=FakeClock(), client=client)


def client_env_names(children: list[Any]) -> list[list[str]]:
    """The HC_* names (never values) in each client env `hc session` handed the spawner."""
    return [sorted(name for name in child.env if name.startswith("HC_")) for child in children]
