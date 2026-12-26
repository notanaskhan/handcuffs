"""Vision point requests (docs/engine/plan.md § 10.7) on the computer-use connection: one small Messages call
with one cropped image and a fenced request, no tools, a short answer. It reuses the computer-use provider's
key handling, warmed client and error rules (hc.providers.anthropic_cu); usage comes back for the cost line.
Nothing here logs; error bodies are never echoed."""

import json
import time
from typing import Any

import httpx

from hc.providers import http_common as http
from hc.providers import pool
from hc.providers.anthropic_cu import ERROR_TYPES, History, parse_turn
from hc.providers.base import ProviderError
from hc.providers.computer_use import CuImage, CuTurn


def body(model: str, system: str, text: str, image: CuImage, max_tokens: int) -> dict[str, Any]:
    source = {"type": "base64", "media_type": image.media_type, "data": image.data}
    return {"model": model, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": [{"type": "image", "source": source},
                                                      {"type": "text", "text": text}]}]}  # fmt: skip


async def ask(provider: Any, system: str, text: str, image: CuImage, *, max_tokens: int = 60,
              timeout_s: float = 8.0) -> CuTurn:  # fmt: skip
    """One point request; the turn's `text` is the model's reply, `usage` its tokens."""
    cfg = provider._config
    headers = provider._headers(History(system=system))
    request = body(provider.model, system, text, image, max_tokens)
    payload = json.dumps(request, separators=(",", ":")).encode()
    client = provider._client or http.new_client(cfg.connect_s, min(cfg.read_s, timeout_s))
    if provider._client is not None:
        if client.is_closed:
            raise ProviderError(http.CLIENT_CLOSED)
        await pool.settle(client)
    start = time.monotonic()
    try:
        response = await client.post(provider._url, content=payload, headers=headers, timeout=timeout_s)
        raw = await response.aread()
    except httpx.HTTPError as err:
        raise ProviderError(http.transport_message(err)) from None
    finally:
        if provider._client is None:
            await client.aclose()
    ms = (time.monotonic() - start) * 1000
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if response.status_code != 200:
        kind = data.get("error", {}).get("type") if isinstance(data, dict) else None
        why = kind if kind in ERROR_TYPES else response.status_code
        raise ProviderError(f"vision point request failed ({why})")
    turn, _ = parse_turn(data, ms)
    return turn
