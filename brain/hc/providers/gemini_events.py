"""Gemini `streamGenerateContent?alt=sse` events to `Chunk`s (F086, docs/sprints/F086.md rev 2).

Docs checked 2026-12-16:
- `GenerateContentResponse` (`candidates`, `promptFeedback`, `usageMetadata`, `modelVersion`), `Candidate`
  (`content`, `finishReason`), `Part` (`text`, `thought`, `thoughtSignature`, `inlineData`,
  `functionCall`), the `FinishReason` and `BlockReason` enums:
  https://aistudio.google.com/api-reference/generate-content (formerly ai.google.dev/api/generate-content)
- Streaming is SSE with one JSON `GenerateContentResponse` per `data:` and no event names:
  https://aistudio.google.com/docs/text-generation?generate-content=true

Rules:
- data-only SSE: any event with an `event:` name is an error;
- an `{"error": ...}` object (after a 200) is "provider reported an error mid-stream", naming only an int
  `code`, never the message or status text;
- `promptFeedback.blockReason` is "provider blocked the prompt", naming the reason only from BLOCK_NAMED;
- `thought` must be a bool (or absent/null), else a shape error;
- text is the concatenation of `candidates[0].content.parts[*].text`; parts with `thought: true`, parts
  with no text (`thoughtSignature` only, `inlineData`, `functionCall`) and empty text are skipped, as are
  chunks with no candidates (usage only) and candidates with no `content`/`parts`;
- `finishReason`: `STOP` ok; `MAX_TOKENS` gives one final empty truncated chunk, emitted only at a clean
  EOF (`end()`); every other value is "provider stopped the response", naming the reason only from
  FINISH_NAMED (an unknown value is not named), and that chunk's text is not yielded;
- after the finish only usage-only chunks may follow; EOF after the finish is the only clean end (a stream
  cut inside an event is refused by `http_stream` first);
- usage (F116; `UsageMetadata` docs checked 2026-12-17, which don't say whether streamed values are
  cumulative, so the last valid one wins): read first in `read()`, before every early return. input =
  `promptTokenCount` + `toolUsePromptTokenCount`, output = `candidatesTokenCount` + `thoughtsTokenCount` (the
  pricing page bills output "including thinking tokens"). Emitted from `end()` on one final empty chunk
  (with the truncated marker when there is one). A malformed usage object is ignored, never an error.
"""

from typing import Any

from hc.providers import http_common as http
from hc.providers.base import Chunk, ProviderError
from hc.providers.http_stream import ENDED_EARLY, EVENT_TYPE, MID_STREAM, SHAPE, ChunkCounter, decode_object
from hc.providers.sse import SSEEvent
from hc.telemetry.usage import Usage, usage_from

FINISH_NAMED = frozenset({
    "SAFETY", "RECITATION", "OTHER", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "LANGUAGE", "IMAGE_SAFETY",
    "MALFORMED_FUNCTION_CALL", "FINISH_REASON_UNSPECIFIED", "IMAGE_PROHIBITED_CONTENT", "IMAGE_OTHER",
    "NO_IMAGE", "IMAGE_RECITATION", "UNEXPECTED_TOOL_CALL", "TOO_MANY_TOOL_CALLS",
    "MISSING_THOUGHT_SIGNATURE", "MALFORMED_RESPONSE",
})  # fmt: skip
BLOCK_NAMED = frozenset({"SAFETY", "OTHER", "BLOCKLIST", "PROHIBITED_CONTENT", "IMAGE_SAFETY"})

STOPPED = "provider stopped the response"
BLOCKED = "provider blocked the prompt"


def _named(message: str, value: object, allowed: frozenset[str]) -> str:
    return message + (f" ({value})" if type(value) is str and value in allowed else "")


class GeminiReader:
    def __init__(self) -> None:
        self._chunks = ChunkCounter()
        self._finished = False
        self._truncated = False
        self._usage: Usage | None = None
        self.done = False  # never set: EOF after the finish is the clean end

    def read(self, event: SSEEvent) -> list[Chunk]:
        if event.event is not None:
            raise ProviderError(EVENT_TYPE)
        obj = decode_object(event.data)
        if obj.get("error") is not None:
            code = http.error_code(obj)
            raise ProviderError(MID_STREAM + (f" (code {code})" if code is not None else ""))
        self._take_usage(obj.get("usageMetadata"))
        feedback = obj.get("promptFeedback")
        candidates = obj.get("candidates")
        if self._finished:
            if feedback is not None or candidates not in (None, []):
                raise ProviderError(SHAPE)  # only usage-only chunks may follow the finish
            return []
        if feedback is not None:
            _check_feedback(feedback)
        if candidates is None:
            return []
        if not isinstance(candidates, list):
            raise ProviderError(SHAPE)
        if not candidates:
            return []
        candidate = candidates[0]
        if not isinstance(candidate, dict):
            raise ProviderError(SHAPE)
        text = _text(candidate)
        reason = candidate.get("finishReason")
        if reason is not None:
            self._finish(reason)
        return [self._chunks.chunk(text)] if text else []

    def end(self) -> list[Chunk]:
        if not self._finished:
            raise ProviderError(ENDED_EARLY)
        if self._truncated or self._usage is not None:
            return [self._chunks.chunk("", truncated=self._truncated, usage=self._usage)]
        return []

    def _take_usage(self, meta: object) -> None:
        if not isinstance(meta, dict):
            return
        prompt = [meta.get("promptTokenCount"), meta.get("toolUsePromptTokenCount", 0)]
        got = usage_from(prompt, [meta.get("candidatesTokenCount", 0), meta.get("thoughtsTokenCount", 0)])
        if got is not None:
            self._usage = got

    def _finish(self, reason: object) -> None:
        if reason == "STOP" or reason == "MAX_TOKENS":
            self._finished = True
            self._truncated = reason == "MAX_TOKENS"
            return
        raise ProviderError(_named(STOPPED, reason, FINISH_NAMED))


def _check_feedback(feedback: object) -> None:
    if not isinstance(feedback, dict):
        raise ProviderError(SHAPE)
    reason = feedback.get("blockReason")
    if reason is not None:
        raise ProviderError(_named(BLOCKED, reason, BLOCK_NAMED))


def _text(candidate: dict[str, Any]) -> str:
    content = candidate.get("content")
    if content is None:
        return ""
    if not isinstance(content, dict):
        raise ProviderError(SHAPE)
    parts = content.get("parts")
    if parts is None:
        return ""
    if not isinstance(parts, list):
        raise ProviderError(SHAPE)
    texts: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            raise ProviderError(SHAPE)
        thought = part.get("thought")
        if thought is not None and type(thought) is not bool:
            raise ProviderError(SHAPE)  # a truthy non-bool must not turn hidden reasoning into answer text
        if thought:
            continue
        text = part.get("text")
        if text is None:
            continue
        if not isinstance(text, str):
            raise ProviderError(SHAPE)
        texts.append(text)
    return "".join(texts)
