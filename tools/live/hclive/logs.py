"""The run's slice of hc's own logs (~/Library/Logs/handcuffs in the VM): the step diagnostics
(steps-YYYYMMDD.jsonl, hc.telemetry.steps_log) and the timing spans (timing-YYYYMMDD.jsonl, incl. the `cost`
spans). Before a run the harness notes each file's size; after it, it reads only what was appended, and keeps
the lines of the CLI agent (`agt_cli`), so the menu-bar app running alongside doesn't leak in. Runs are
sequential, so the slice is the run's own.

Metrics: cost (sum of `cost_musd` of `cost` / `decision_cost` spans; a span without a price is priced at the
configured fallback, so the budget never undercounts), tokens, and time to first action (first `dispatch` span
or `acting` step, minus the run's first logged line; both logs use the same monotonic clock)."""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from hclive.env import Env

LOG_DIR = "Library/Logs/handcuffs"
CLI_AGENT = "agt_cli"
COST_SPANS = frozenset({"cost", "decision_cost"})


def log_dir(env: Env) -> str:
    home = env.run(["/bin/sh", "-c", 'printf %s "$HOME"'], timeout=10)
    if not home.ok or not home.text().startswith("/"):
        raise OSError("can't read $HOME in the environment")
    return f"{home.text()}/{LOG_DIR}"


def sizes(env: Env, folder: str) -> dict[str, int]:
    """name -> byte size of every timing-*/steps-* JSONL file (an absent folder: none yet)."""
    got = env.run(
        [
            "/usr/bin/find",
            folder,
            "-maxdepth",
            "1",
            "-type",
            "f",
            "-name",
            "*.jsonl",
            "-exec",
            "/usr/bin/stat",
            "-f",
            "%z %N",
            "{}",
            "+",
        ],
        timeout=20,
    )
    out: dict[str, int] = {}
    if not got.ok:
        return out
    for line in got.text().splitlines():
        size, _, path = line.partition(" ")
        name = path.rsplit("/", 1)[-1]
        if size.isdigit() and name.startswith(("timing-", "steps-")):
            out[name] = int(size)
    return out


def read_since(env: Env, folder: str, before: Mapping[str, int]) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for name, size in sorted(sizes(env, folder).items()):
        start = before.get(name, 0)
        if size <= start:
            continue
        got = env.run(["/usr/bin/tail", "-c", f"+{start + 1}", f"{folder}/{name}"], timeout=30)
        if got.ok:
            out[name] = got.stdout
    return out


def parse_lines(raw: bytes) -> list[dict[str, Any]]:
    rows = []
    for line in raw.decode("utf-8", "replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("agent") == CLI_AGENT:
            rows.append(row)
    return rows


@dataclass
class Slice:
    steps: list[dict[str, Any]] = field(default_factory=list)
    spans: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def of(cls, files: Mapping[str, bytes]) -> Slice:
        found = cls()
        for name, raw in sorted(files.items()):
            (found.steps if name.startswith("steps-") else found.spans).extend(parse_lines(raw))
        found.steps.sort(key=lambda r: r.get("ts_ns", 0))
        found.spans.sort(key=lambda r: r.get("ts_ns", 0))
        return found


@dataclass(frozen=True, slots=True)
class Prices:
    """Fallback USD per 1M tokens for a cost span hc couldn't price (deliberately high by default)."""

    input_usd: float = 15.0
    output_usd: float = 75.0


@dataclass(frozen=True, slots=True)
class Cost:
    usd: float
    in_tokens: int
    out_tokens: int
    estimated: bool  # some span had no price from hc and the fallback was used


def cost(spans: Iterable[Mapping[str, Any]], fallback: Prices = Prices()) -> Cost:
    usd, tin, tout, estimated = 0.0, 0, 0, False
    for row in spans:
        if row.get("span") not in COST_SPANS:
            continue
        i, o = int(row.get("in_tokens") or 0), int(row.get("out_tokens") or 0)
        tin, tout = tin + i, tout + o
        musd = row.get("cost_musd")
        if isinstance(musd, int):
            usd += musd / 1_000_000
        else:
            estimated = True
            usd += (i * fallback.input_usd + o * fallback.output_usd) / 1_000_000
    return Cost(round(usd, 6), tin, tout, estimated)


def first_action_ms(found: Slice) -> float | None:
    stamps = [r["ts_ns"] for r in (*found.spans, *found.steps) if isinstance(r.get("ts_ns"), int)]
    acted = [
        r["ts_ns"] for r in found.spans if r.get("span") == "dispatch" and isinstance(r.get("ts_ns"), int)
    ]
    acted += [
        r["ts_ns"] for r in found.steps if r.get("event") == "acting" and isinstance(r.get("ts_ns"), int)
    ]
    if not stamps or not acted:
        return None
    return round(float(min(acted) - min(stamps)) / 1e6, 1)


def span_summary(spans: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, float]]:
    """Per span name: count and total ms (the record's timing view)."""
    out: dict[str, dict[str, float]] = {}
    for row in spans:
        name, ms = row.get("span"), row.get("ms")
        if isinstance(name, str) and isinstance(ms, int | float):
            agg = out.setdefault(name, {"n": 0, "ms": 0.0})
            agg["n"] += 1
            agg["ms"] = round(agg["ms"] + float(ms), 1)
    return out
