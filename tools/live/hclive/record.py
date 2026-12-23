"""One run's record (record.json in the run's results folder): what was asked, what hc did (its steps-log
lines and timing spans for this run), what the screen looked like (screenshot files), the end state the
checks saw, pass / fail with a root-cause guess, cost and timing. Records stay on the machine that ran the
harness (the results folder is git-ignored): hc's stdout can hold on-screen text."""

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

OUT_MAX = 64 * 1024


@dataclass
class Record:
    scenario: str
    level: int
    attempt: int
    task: str
    app: str
    passed: bool = False
    cause: str | None = None  # hclive.classify.CAUSES, failures only
    why: str = ""
    setup: list[dict[str, Any]] = field(default_factory=list)
    checks: list[dict[str, Any]] = field(default_factory=list)
    exit_code: int | None = None
    timed_out: bool = False
    budget_stopped: bool = False
    duration_s: float = 0.0
    first_action_ms: float | None = None
    cost_usd: float = 0.0
    cost_estimated: bool = False
    in_tokens: int = 0
    out_tokens: int = 0
    steps: list[dict[str, Any]] = field(default_factory=list)
    spans: dict[str, dict[str, float]] = field(default_factory=dict)
    screenshots: list[str] = field(default_factory=list)
    stdout: str = ""
    stderr: str = ""
    captured: dict[str, str] = field(default_factory=dict)
    started: str = ""

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["stdout"], data["stderr"] = self.stdout[-OUT_MAX:], self.stderr[-OUT_MAX:]
        return data


def save(record: Record, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "record.json"
    path.write_text(json.dumps(record.to_json(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def load_all(root: Path) -> list[dict[str, Any]]:
    out = []
    for path in sorted(root.rglob("record.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError, OSError:
            continue
        if isinstance(data, dict) and "scenario" in data:
            data["_path"] = str(path.parent)
            out.append(data)
    return out
