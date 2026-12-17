"""F095 contract verification 3 (evaluator FAIL on d8ba91e): `hc run` end to end with `[stt] provider =
"openai"`. The speech sentence is printed before any provider call; with `--private` there is no speech
sentence and the label says `speech: off (Private mode)`. Nothing is transcribed (no audio path yet).
Offline: the routed planner's host is unreachable here, so the turn itself fails, as in the F089 slow test."""

import asyncio
import io
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FakeSpawner
from e2e.test_run_cli import HOSTS, client_bin, recorder
from hc.cli import run_cmd
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.anthropic import AnthropicProvider
from hc.providers.openai_compat import OpenAICompatProvider
from hc.providers.routing import Router
from hc.providers.routing_config import parse_routing
from hc.providers.stt_openai import OpenAISttProvider
from hc.session import planner_route
from hc.session.run_once import RunSettings

__all__ = ["client_bin"]

LOCAL = {"provider": "ollama", "model": "fake-chat-model", "base_url": "http://localhost:11434/v1"}
CLOUD = {"provider": "anthropic", "model": "fake-claude-model"}
STT = {"provider": "openai", "model": "whisper-1"}
SPEECH = "Your recorded speech is sent to api.openai.com for transcription."
LOCAL_LABELS = "models: planner: local (ollama), decisions: local (heuristics), "
CLOUD_LABELS = "models: planner: cloud (anthropic), decisions: local (heuristics), "


async def go(short_tmp: Path, tmp_path: Path, client: Path, monkeypatch: pytest.MonkeyPatch, *,
             planner: dict[str, Any], private: bool) -> tuple[list[tuple[str, str]], str]:  # fmt: skip
    """Run `hc run` with routing {planner, [stt] openai}; return the ordered events (printed lines and
    provider calls) and stdout."""
    config = parse_routing({"planner": planner, "stt": STT})
    events: list[tuple[str, str]] = []
    real_line = run_cmd._line

    def line(stream: Any, text: str) -> None:
        events.append(("line", text))
        real_line(stream, text)

    def stream(self: Any, request: Any) -> Any:
        events.append(("provider", type(self).__name__))
        raise AssertionError("offline: the planner call is only recorded")

    async def transcribe(*_: Any, **__: Any) -> Any:
        raise AssertionError("hc run never transcribes")

    def offline_router(**kw: Any) -> Router:
        return Router(config, clock=kw["clock"], client_factory=kw["client_factory"])

    monkeypatch.setattr(planner_route, "load_router", offline_router)
    monkeypatch.setattr(run_cmd, "_line", line)
    monkeypatch.setattr(OpenAICompatProvider, "stream", stream)
    monkeypatch.setattr(AnthropicProvider, "stream", stream)
    monkeypatch.setattr(OpenAISttProvider, "transcribe", transcribe)
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client,
                    spawn=FakeSpawner(recorder), clock=FakeClock(), base_env={"HOME": "/Users/nobody"},
                    stdout=io.StringIO(), stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    language=lambda: "en", settings=RunSettings(reply_grace_s=1.0))  # fmt: skip
    await asyncio.wait_for(run_task(RunArgs("Add bread", "Notes", False, private), cfg), 20)
    return events, cfg.stdout.getvalue()  # type: ignore[attr-defined]


def first(events: list[tuple[str, str]], kind: str) -> int:
    return next(i for i, (k, _) in enumerate(events) if k == kind)


@pytest.mark.asyncio
async def test_speech_sentence_comes_before_any_provider_call(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events, out = await go(short_tmp, tmp_path, client_bin, monkeypatch, planner=LOCAL, private=False)
    golden = LOCAL_LABELS + "speech: cloud (openai). " + SPEECH
    assert golden in out.splitlines()
    shown = events.index(("line", golden))
    assert ("provider", "OpenAICompatProvider") in events and shown < first(events, "provider")


@pytest.mark.asyncio
async def test_private_has_no_speech_sentence_and_a_local_planner_no_line(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, out = await go(short_tmp, tmp_path, client_bin, monkeypatch, planner=LOCAL, private=True)
    assert "recorded speech" not in out and "api.openai.com" not in out and "models:" not in out


@pytest.mark.asyncio
async def test_private_with_a_cloud_planner_says_speech_is_off(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events, out = await go(short_tmp, tmp_path, client_bin, monkeypatch, planner=CLOUD, private=True)
    golden = (CLOUD_LABELS + "speech: off (Private mode). Sent to api.anthropic.com: your task text and the "
              "app's element text (labels and values; no screenshots).")  # fmt: skip
    assert golden in out.splitlines()
    assert "recorded speech" not in out and "api.openai.com" not in out
    assert events.index(("line", golden)) < first(events, "provider")
