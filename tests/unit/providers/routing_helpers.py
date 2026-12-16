"""Shared fakes for the routing tests (F088): temp config files, an injectable stat/uid provider, and the
three golden configs. Fake key-shaped strings only; no network (MockTransport), no real config dir."""

import os
import traceback
from dataclasses import dataclass
from pathlib import Path

from hc.providers.routing import FileAccess, RoutingConfig, RoutingError, load_routing

FAKE_KEY = "sk-test-FAKE0000routingkey0000000000"
ANTHROPIC_ENV = "HC_ANTHROPIC_KEY"

CLOUD_PLANNER_LOCAL_DECISIONS = """
[planner]
provider = "anthropic"
model = "fake-claude-model"
base_url = "https://api.anthropic.com"

[decisions]
provider = "ollama"
model = "llama3.2:3b"
base_url = "http://localhost:11434/v1"
"""

LOCAL_PLANNER_ONLY = """
[planner]
provider = "vllm"
model = "fake-chat-model"
base_url = "https://localhost:8000/v1"
"""

ALL_CLOUD_CUSTOM = """
[planner]
provider = "openai"
model = "fake-chat-model"
base_url = "https://localhost.evil.com/v1"
allow_custom_host = true
key_env = "HC_OPENAI_WORK"

[decisions]
provider = "gemini"
model = "fake-gemini-model"

[stt]
provider = "on_device"
"""

GOLDENS = [
    (CLOUD_PLANNER_LOCAL_DECISIONS, "planner: cloud (anthropic), decisions: local (ollama), speech: local",
     ("api.anthropic.com",)),
    (LOCAL_PLANNER_ONLY, "planner: local (vllm), decisions: local (heuristics), speech: local", ()),
    (ALL_CLOUD_CUSTOM, "planner: cloud (openai), decisions: cloud (gemini), speech: local",
     ("generativelanguage.googleapis.com", "localhost.evil.com")),
]  # fmt: skip


def write(tmp: Path, text: str | bytes, mode: int = 0o600, name: str = "routing.toml") -> Path:
    path = tmp / name
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    return path


def load(tmp: Path, text: str | bytes, access: FileAccess | None = None) -> RoutingConfig:
    return load_routing(write(tmp, text), access=access)


@dataclass(frozen=True)
class FakeStat:
    st_mode: int
    st_uid: int
    st_size: int


def with_uid(uid: int) -> FileAccess:
    """Real files, but the descriptor's stat reports another owner."""

    def fstat(fd: int) -> FakeStat:
        real = os.fstat(fd)
        return FakeStat(real.st_mode, uid, real.st_size)

    return FileAccess(fstat=fstat, stat=os.stat, uid=os.getuid)


def assert_no_values(err: BaseException, *values: str) -> None:
    """A RoutingError with no chain whose str, repr and formatted traceback hold none of `values`."""
    assert isinstance(err, RoutingError)
    assert err.__cause__ is None and err.__context__ is None
    texts = [str(err), repr(err), "".join(traceback.format_exception(err))]
    for text in texts:
        for value in values:
            assert value not in text, value
