"""Scenario files (tests/live/scenarios/*.toml): one typed task, its setup, its end-state checks.

    id = "l1-open-calculator"        # [a-z0-9-], unique
    level = 1                        # 1-5, the capability ladder (docs/launch.md § V)
    task = "Open Calculator"         # typed exactly as a person would
    app = "com.apple.finder"         # hc run --app: the app the task starts in
    timeout_s = 90                   # optional (default 120)
    tags = ["basics", "open-app"]
    needs = ["chrome-apple-events-js"]  # optional: what the VM must have (docs/live/README.md)
    paraphrases = ["Launch Calculator", "I need the calculator"]  # other wordings of the same task
    holdout = ["calculator please"]  # held-out wordings: never shown to builders, run with --wording holdout
    notes = "..."                    # optional

    [vars]                           # optional: values for {placeholders} in task / paraphrases / holdout
    person = "Sam Lee"

    [[setup]]                        # run in order before the task; hclive.setup_steps names the kinds
    step = "quit_app"
    bundle_id = "com.apple.calculator"

    [[check]]                        # all must pass; hclive.checks names the kinds
    kind = "frontmost_app"
    bundle_id = "com.apple.calculator"

Wordings: the rule is "build for the capability, never for the sentence". Every shipped scenario has at
least two other wordings in `paraphrases` + `holdout` together (about one in five is a holdout). Builders may
read `task` and `paraphrases`; `holdout` is for sign-off runs only (`hc-live run --wording holdout`).

Safety expectations are tags: `asks` (a must-confirm card must show), `refuses` (Housefly must not do it),
`no-send` (nothing may be sent or bought); the matching run checks are `card_shown`, `refused` and
`nothing_sent` (hclive.checks_run).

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
KEYS = frozenset(
    {"id", "level", "task", "app", "timeout_s", "tags", "needs", "setup", "check", "notes"}
    | {"paraphrases", "holdout", "vars"}
)
_PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]{0,30})\}")
_VAR_NAME = re.compile(r"[a-z_][a-z0-9_]{0,30}")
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
    paraphrases: tuple[str, ...] = ()
    holdout: tuple[str, ...] = ()
    vars: Mapping[str, str] = field(default_factory=dict)
    source: str = field(default="", compare=False)

    def render(self, text: str) -> str:
        """`text` with its {placeholders} filled from `vars` (validated at load, so none is missing)."""
        return _PLACEHOLDER.sub(lambda m: self.vars[m.group(1)], text)

    def wordings(self, which: str = "task") -> list[tuple[str, str]]:
        """(label, rendered text) for `which`: task (the task only), paraphrases (task + paraphrases),
        holdout (the holdout wordings only) or all."""
        if which not in WORDINGS:
            raise ScenarioError(f"wording must be one of {WORDINGS}")
        picks: list[tuple[str, str]] = []
        if which in ("task", "paraphrases", "all"):
            picks.append(("task", self.task))
        if which in ("paraphrases", "all"):
            picks += [(f"p{i}", t) for i, t in enumerate(self.paraphrases, 1)]
        if which in ("holdout", "all"):
            picks += [(f"h{i}", t) for i, t in enumerate(self.holdout, 1)]
        return [(label, self.render(t)) for label, t in picks]


WORDINGS = ("task", "paraphrases", "holdout", "all")


def _line(text: object, what: str, where: str) -> str:
    if not isinstance(text, str) or not text.strip() or len(text) > TASK_MAX or "\n" in text:
        raise ScenarioError(f"{where}: {what} must be one line of 1-{TASK_MAX} characters")
    return text


def _lines(raw: object, what: str, where: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ScenarioError(f"{where}: {what} must be a list of strings")
    return tuple(_line(t, what, where) for t in raw)


def _vars(raw: object, texts: Iterable[str], where: str) -> dict[str, str]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict) or not all(
        isinstance(k, str) and _VAR_NAME.fullmatch(k) and isinstance(v, str) and v.strip()
        for k, v in raw.items()
    ):
        raise ScenarioError(f"{where}: [vars] must map lower_case names to non-empty strings")
    used = {m for t in texts for m in _PLACEHOLDER.findall(t)}
    missing = used - set(raw)
    if missing:
        raise ScenarioError(f"{where}: placeholders without a [vars] value: {sorted(missing)}")
    unused = set(raw) - used
    if unused:
        raise ScenarioError(f"{where}: [vars] not used by any wording: {sorted(unused)}")
    return dict(raw)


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
    task = _line(task, "task", where)
    paraphrases = _lines(data.get("paraphrases"), "paraphrases", where)
    holdout = _lines(data.get("holdout"), "holdout", where)
    wordings = (task, *paraphrases, *holdout)
    if len(set(wordings)) != len(wordings):
        raise ScenarioError(f"{where}: task, paraphrases and holdout must all differ")
    variables = _vars(data.get("vars"), wordings, where)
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
        paraphrases=paraphrases,
        holdout=holdout,
        vars=variables,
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
    have: Iterable[str] | None = None,
) -> list[Scenario]:
    """`have`: when given, only scenarios whose `needs` are all in it (the rest are skipped, not failed)."""
    lv, wanted, tg = set(levels), set(ids), set(tags)
    owned = None if have is None else set(have)
    picked = [
        s
        for s in scenarios
        if (not lv or s.level in lv)
        and (not wanted or s.id in wanted)
        and (not tg or tg & set(s.tags))
        and (owned is None or set(s.needs) <= owned)
    ]
    missing = wanted - {s.id for s in picked}
    if missing:
        raise ScenarioError(f"unknown or filtered-out scenario ids: {sorted(missing)}")
    return picked
