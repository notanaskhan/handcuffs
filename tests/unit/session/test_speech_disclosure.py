"""F095 feature step 3 ("Cloud STT shows privacy disclosure flag"), section 4 and rev 2 item 1: model
hosts and the speech host are disclosed separately, Private mode keeps speech local, and `hc check` never
lists the STT host or sends it anything."""

import asyncio
from pathlib import Path

import pytest

from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.session import run_text
from hc.session.check_once import CheckConfig, check_models
from hc.session.planner_route import PlannerRoute, load_planner
from unit.providers.check_helpers import Recorder, mock_client, source
from unit.providers.routing_helpers import write

LOCAL = '[planner]\nprovider = "ollama"\nmodel = "llama3.2:3b"\n'
CLOUD = '[planner]\nprovider = "anthropic"\nmodel = "fake-claude-model"\n'
OPENAI_STT = '[stt]\nprovider = "openai"\nmodel = "whisper-1"\n'
CUSTOM_STT = ('[stt]\nprovider = "openai"\nmodel = "whisper-1"\nbase_url = "https://stt.example.com/v1"\n'
              "allow_custom_host = true\n")  # fmt: skip
REMOTE_WHISPER = ('[stt]\nprovider = "whisper_cpp"\nmodel = "ggml-base.en"\n'
                  'base_url = "https://stt.example.com"\nallow_custom_host = true\n')  # fmt: skip
LOCAL_WHISPER = '[stt]\nprovider = "whisper_cpp"\nmodel = "ggml-base.en"\n'
MODELS = ("Sent to api.anthropic.com: your task text and the app's element text (labels and values; "
          "no screenshots).")  # fmt: skip
L = "models: planner: local (ollama), decisions: local (heuristics), "
C = "models: planner: cloud (anthropic), decisions: local (heuristics), "
OPENAI_SPEECH = "Your recorded speech is sent to api.openai.com for transcription."
CUSTOM_SPEECH = "Your recorded speech is sent to stt.example.com for transcription."


def shown(tmp: Path, text: str, private: bool = False) -> str | None:
    route = load_planner(FakeClock(), routing_path=write(tmp, text), private=private)
    assert isinstance(route, PlannerRoute)
    asyncio.run(route.aclose())
    return route.disclosure


@pytest.mark.parametrize(("text", "private", "golden"), [
    (CLOUD, False, C + "speech: local. " + MODELS),
    (LOCAL + LOCAL_WHISPER, False, None),
    (LOCAL + OPENAI_STT, False, L + "speech: cloud (openai). " + OPENAI_SPEECH),
    (CLOUD + OPENAI_STT, False, C + "speech: cloud (openai). " + MODELS + " " + OPENAI_SPEECH),
    (LOCAL + CUSTOM_STT, False, L + "speech: cloud (openai, custom host). " + CUSTOM_SPEECH),
    (LOCAL + REMOTE_WHISPER, False, L + "speech: cloud (whisper_cpp, custom host). " + CUSTOM_SPEECH),
    (LOCAL + OPENAI_STT, True, None),
    (CLOUD + OPENAI_STT, True, C + "speech: local (Private mode). " + MODELS),
])  # fmt: skip
def test_disclosure_goldens(tmp_path: Path, text: str, private: bool, golden: str | None) -> None:
    got = shown(tmp_path, text, private)
    assert got == golden
    assert got is None or "Sent to :" not in got


def test_disclosure_is_none_without_hosts() -> None:
    assert run_text.disclosure("planner: local (ollama)", (), None) is None


def check(tmp: Path, text: str) -> list[str]:
    (tmp / "cfg").mkdir(mode=0o700)
    lines: list[str] = []
    rec = Recorder()
    clock = FakeClock()
    providers = {"planner": FakeProvider([Text("ok")], name="anthropic" if "anthropic" in text else "ollama")}
    cfg = CheckConfig(clock=clock, out=lines.append, err=lines.append, now=lambda: 1_800_000_000.0,
                      cache_dir=tmp / "handcuffs", timing_dir=None, routing_path=write(tmp / "cfg", text),
                      providers=providers, clients=source(mock_client(rec)))  # fmt: skip
    assert asyncio.run(check_models(cfg)) == 0
    assert all("stt.example.com" not in str(r.url) and "openai" not in str(r.url) for r in rec.seen)
    return lines


def test_hc_check_with_only_a_cloud_stt_discloses_nothing(tmp_path: Path) -> None:
    lines = check(tmp_path, LOCAL + OPENAI_STT)
    assert not any("hc check sends" in line for line in lines)
    assert not any("api.openai.com" in line for line in lines)
    assert "speech: openai whisper-1 (cloud) | not probed" in lines


def test_hc_check_lists_the_planner_host_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_ANTHROPIC_KEY", "sk-test-dummy-check-key-000000")
    lines = check(tmp_path, CLOUD + CUSTOM_STT)
    (disclosure,) = [line for line in lines if line.startswith("hc check sends")]
    assert "api.anthropic.com" in disclosure and "stt.example.com" not in disclosure
    assert "speech: openai whisper-1 (cloud, custom host) | not probed" in lines


def test_hc_check_local_whisper_line(tmp_path: Path) -> None:
    assert "speech: whisper_cpp ggml-base.en (local) | not probed" in check(tmp_path, LOCAL + LOCAL_WHISPER)
