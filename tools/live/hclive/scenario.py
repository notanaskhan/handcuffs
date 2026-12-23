"""Scenario files (tests/live/scenarios/*.toml): one typed task, its setup, its end-state checks.

    id = "l1-open-calculator"        # [a-z0-9-], unique
    level = 1                        # 1-5, the capability ladder (docs/launch.md § V)
    task = "Open Calculator"         # typed exactly as a person would
    app = "com.apple.finder"         # hc run --app: the app the task starts in
    timeout_s = 90                   # optional (default 120)
    tags = ["basics", "open-app"]
    needs = ["chrome-apple-events-js"]  # optional: what the VM must have (docs/live/README.md)

    [[setup]]                        # run in order before the task; hclive.setup_steps names the kinds
    step = "quit_app"
    bundle_id = "com.apple.calculator"

    [[check]]                        # all must pass; hclive.checks names the kinds
    kind = "frontmost_app"
    bundle_id = "com.apple.calculator"

Validation is strict (unknown keys, kinds or bad values fail the whole load with the file named), so a typo
never silently weakens a check.
"""

import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_BUNDLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,254}")
_TAG = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
KEYS = frozenset({"id", "level", "task", "app", "timeout_s", "tags", "needs", "setup", "check", "notes"})
DEFAULT_TIMEOUT_S = 120
TASK_MAX = 500


class ScenarioError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Step:
    kind: str
    params: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Scenario:
    id: str
    level: int
    task: str
    app: str
    checks: tuple[Step, ...]
    setup: tuple[Step, ...] = ()
    timeout_s: int = DEFAULT_TIMEOUT_S
    tags: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    notes: str = ""
    source: str = field(default="", compare=False)


def _steps(raw: object, key: str, kinds: Mapping[str, frozenset[str]], where: str) -> tuple[Step, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ScenarioError(f"{where}: [[{'setup' if key == 'step' else 'check'}]] must be a list of tables")
    out = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict) or not isinstance(item.get(key), str):
            raise ScenarioError(f"{where}: entry {i} needs a string `{key}`")
        kind = item[key]
        if kind not in kinds:
            raise ScenarioError(f"{where}: entry {i}: unknown {key} {kind!r}")
        params = {k: v for k, v in item.items() if k != key}
        allowed = kinds[kind]
        extra = set(params) - allowed
        if extra:
            raise ScenarioError(f"{where}: entry {i} ({kind}): unknown keys {sorted(extra)}")
        out.append(Step(kind, params))
    return tuple(out)


def _strs(raw: object, pattern: re.Pattern[str], what: str, where: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(t, str) and pattern.fullmatch(t) for t in raw):
        raise ScenarioError(f"{where}: {what} must be a list of [a-z0-9-] words")
    return tuple(raw)


def parse_scenario(
    data: Mapping[str, Any],
    where: str,
    *,
    setup_kinds: Mapping[str, frozenset[str]],
    check_kinds: Mapping[str, frozenset[str]],
) -> Scenario:
    extra = set(data) - KEYS
    if extra:
        raise ScenarioError(f"{where}: unknown keys {sorted(extra)}")
    sid, level, task, app = data.get("id"), data.get("level"), data.get("task"), data.get("app")
    if not isinstance(sid, str) or not _ID.fullmatch(sid):
        raise ScenarioError(f"{where}: id must be [a-z0-9-], 1-64 characters")
    if type(level) is not int or not 1 <= level <= 5:
        raise ScenarioError(f"{where}: level must be an integer 1-5")
    if not isinstance(task, str) or not task.strip() or len(task) > TASK_MAX or "\n" in task:
        raise ScenarioError(f"{where}: task must be one line of 1-{TASK_MAX} characters")
    if not isinstance(app, str) or not _BUNDLE.fullmatch(app):
        raise ScenarioError(f"{where}: app must be a bundle id")
    timeout = data.get("timeout_s", DEFAULT_TIMEOUT_S)
    if type(timeout) is not int or not 5 <= timeout <= 900:
        raise ScenarioError(f"{where}: timeout_s must be an integer 5-900")
    notes = data.get("notes", "")
    if not isinstance(notes, str):
        raise ScenarioError(f"{where}: notes must be a string")
    checks = _steps(data.get("check"), "kind", check_kinds, where)
    if not checks:
        raise ScenarioError(f"{where}: at least one [[check]] is required")
    return Scenario(
        id=sid,
        level=level,
        task=task,
        app=app,
        checks=checks,
        setup=_steps(data.get("setup"), "step", setup_kinds, where),
        timeout_s=timeout,
        tags=_strs(data.get("tags"), _TAG, "tags", where),
        needs=_strs(data.get("needs"), _TAG, "needs", where),
        notes=notes,
        source=where,
    )


def load_dir(
    folder: Path, *, setup_kinds: Mapping[str, frozenset[str]], check_kinds: Mapping[str, frozenset[str]]
) -> list[Scenario]:
    out: list[Scenario] = []
    seen: set[str] = set()
    for path in sorted(folder.glob("*.toml")):
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ScenarioError(f"{path.name}: not valid TOML ({exc})") from None
        found = parse_scenario(data, path.name, setup_kinds=setup_kinds, check_kinds=check_kinds)
        if found.id in seen:
            raise ScenarioError(f"{path.name}: duplicate id {found.id!r}")
        seen.add(found.id)
        out.append(found)
    return sorted(out, key=lambda s: (s.level, s.id))


def select(
    scenarios: Iterable[Scenario],
    *,
    levels: Iterable[int] = (),
    ids: Iterable[str] = (),
    tags: Iterable[str] = (),
) -> list[Scenario]:
    lv, wanted, tg = set(levels), set(ids), set(tags)
    picked = [
        s
        for s in scenarios
        if (not lv or s.level in lv) and (not wanted or s.id in wanted) and (not tg or tg & set(s.tags))
    ]
    missing = wanted - {s.id for s in picked}
    if missing:
        raise ScenarioError(f"unknown or filtered-out scenario ids: {sorted(missing)}")
    return picked
