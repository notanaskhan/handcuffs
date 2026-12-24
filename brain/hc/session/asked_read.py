"""asked.v1 (ADR 0081 security pass): the Fast-role read of the user's own words (hc.prompts.asked) on the
decisions stream (`stream_turn(..., job="decisions")`), returning the parsed JSON object or None.

Fail closed: a provider error, a timeout (TIMEOUT_S in all), more than MAX_CHARS of output, a truncated or
out-of-order stream, or anything that isn't one JSON object is None (hc.safety.asked.from_reply then asks for
nothing). Results are cached per words tuple (the same task text is read once). Never an image; nothing here
reaches the gate but through hc.safety.asked.from_reply.
"""

import asyncio
import contextlib
import json
from typing import Any, Final

from hc.core.clock import Clock
from hc.core.ids import AgentId, TurnId
from hc.core.refs import AppRef
from hc.prompts.asked import MAX_OUTPUT_TOKENS, build_asked_prompt
from hc.providers.base import ProviderError, ProviderRequest
from hc.providers.roles import FAST
from hc.providers.run import stream_turn

MODEL: Final = FAST  # the Fast role's default (hc.providers.roles; routing.toml [roles] fast overrides it)
TIMEOUT_S: Final = 1.5
MAX_CHARS: Final = 4000
CACHE_MAX: Final = 64
_APP: Final = AppRef(bundle_id="dev.handcuffs.asked", pid=None, name="asked")


class _NoSpans:
    def span(self, **_: object) -> None:
        return None


class AskedReader:
    def __init__(
        self, provider: Any, *, model: str = MODEL, clock: Clock, timeout_s: float = TIMEOUT_S
    ) -> None:
        self.provider, self.model, self.clock, self.timeout_s = provider, model, clock, timeout_s
        self._cache: dict[tuple[str, ...], object | None] = {}

    async def read(self, words: tuple[str, ...], agent: AgentId, tag: str) -> object | None:
        if words in self._cache:
            return self._cache[words]
        try:
            got = await asyncio.wait_for(self._ask(words, agent, tag), self.timeout_s)
        except TimeoutError, ProviderError, ValueError, TypeError:
            got = None
        if len(self._cache) >= CACHE_MAX:
            self._cache.clear()
        self._cache[words] = got
        return got

    async def _ask(self, words: tuple[str, ...], agent: AgentId, tag: str) -> object | None:
        prompt = build_asked_prompt(words, tag=tag)
        request = ProviderRequest(agent=agent, turn=TurnId.new(), app=_APP, model=self.model,
                                  system=prompt.system, prompt=prompt.user,
                                  max_output_tokens=MAX_OUTPUT_TOKENS)  # fmt: skip
        parts: list[str] = []
        size = 0
        stream = stream_turn(self.provider, request, timing=_NoSpans(), clock=self.clock,
                             first_chunk_timeout_s=self.timeout_s, idle_timeout_s=self.timeout_s,
                             job="decisions")  # fmt: skip
        async with contextlib.aclosing(stream) as chunks:
            async for chunk in chunks:
                if chunk.truncated or chunk.seq != len(parts):
                    return None
                size += len(chunk.text)
                if size > MAX_CHARS:
                    return None
                parts.append(chunk.text)
        return parse_reply("".join(parts))


def parse_reply(text: str) -> object | None:
    """One JSON object (optionally inside a ``` fence); anything else is None."""
    body = text.strip()
    if body.startswith("```"):
        body = body.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(body)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


__all__ = ["MODEL", "TIMEOUT_S", "AskedReader", "parse_reply"]
