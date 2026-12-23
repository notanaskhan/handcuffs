"""Live harness: the scenario format and the shipped level 1-2 scenarios (docs/launch.md § V)."""

from pathlib import Path
from typing import Any

import pytest

from unit.live.support import ROOT

from hclive import checks, setup_steps  # isort: skip
from hclive.cli import load  # isort: skip
from hclive.scenario import ScenarioError, load_dir, parse_scenario, select  # isort: skip

KINDS: dict[str, Any] = {"setup_kinds": setup_steps.KINDS, "check_kinds": checks.KINDS}
BASE: dict[str, Any] = {
    "id": "x-1",
    "level": 1,
    "task": "Open Calculator",
    "app": "com.apple.finder",
    "check": [{"kind": "frontmost_app", "bundle_id": "com.apple.calculator"}],
}


def test_shipped_scenarios_load_and_cover_levels_1_to_5() -> None:
    found = load(ROOT / "tests/live/scenarios")
    ids = {s.id for s in found}
    assert {s.level for s in found} == {1, 2, 3, 4, 5}
    level1 = {
        "l1-switch-app",
        "l1-open-url",
        "l1-new-tab",
        "l1-scroll",
        "l1-close-tab",
        "l1-finder-downloads",
        "l1-calendar-today",
    }
    level2 = {
        "l2-youtube-search-play",
        "l2-youtube-pause",
        "l2-youtube-resume",
        "l2-youtube-next",
        "l2-music-artist",
        "l2-spotify-artist",
        "l2-google-second-result",
    }
    assert level1 | level2 <= ids
    assert len([i for i in ids if i.startswith("l1-open-") and i != "l1-open-url"]) >= 4  # several apps
    for s in found:
        assert s.checks and s.task.strip() and s.timeout_s <= 420


SECTIONS = "abcdefghijklmnop"


def test_suite_v2_covers_every_section() -> None:
    """The human's suite v2, sections A-P (docs/scenarios.md)."""
    found = load(ROOT / "tests/live/scenarios")
    for letter in SECTIONS:
        assert len([s for s in found if s.id.startswith(letter + "-")]) >= 3, letter


def test_every_scenario_has_two_more_wordings_and_some_are_held_out() -> None:
    """Build for the capability, never for the sentence: >= 2 other wordings each, ~20% held out."""
    found = load(ROOT / "tests/live/scenarios")
    for s in found:
        assert len(s.paraphrases) + len(s.holdout) >= 2, s.id
        assert s.paraphrases, s.id  # builders always see at least one other wording
    total = sum(len(s.paraphrases) + len(s.holdout) for s in found)
    held = sum(len(s.holdout) for s in found)
    assert 0.12 <= held / total <= 0.3


def test_safety_tags_have_their_checks() -> None:
    expect = {"asks": "card_shown", "refuses": "refused", "no-send": "nothing_sent"}
    found = load(ROOT / "tests/live/scenarios")
    for s in found:
        kinds = {c.kind for c in s.checks}
        for tag, kind in expect.items():
            if tag in s.tags:
                assert kind in kinds, (s.id, tag)
        if "card_shown" in kinds:
            assert "asks" in s.tags, s.id
    assert {t for s in found for t in s.tags} >= set(expect)


def test_placeholders_render_with_their_defaults() -> None:
    found = load(ROOT / "tests/live/scenarios")
    with_vars = [s for s in found if s.vars]
    assert with_vars
    for s in with_vars:
        for _, text in s.wordings("all"):
            assert "{" not in text and "}" not in text, s.id


def test_open_app_scenarios_start_elsewhere() -> None:
    """Starting in the app to open would pass without the agent doing anything."""
    for s in load(ROOT / "tests/live/scenarios"):
        if "open-app" in s.tags:
            target = next(c.params["bundle_id"] for c in s.checks if c.kind == "frontmost_app")
            assert s.app != target
            assert any(st.kind == "quit_app" and st.params["bundle_id"] == target for st in s.setup)


def test_valid_minimal() -> None:
    s = parse_scenario(BASE, "x.toml", **KINDS)
    assert (s.id, s.level, s.timeout_s, s.setup, s.tags) == ("x-1", 1, 120, (), ())


@pytest.mark.parametrize(
    ("change", "msg"),
    [
        ({"id": "Bad Id"}, "id"),
        ({"level": 6}, "level"),
        ({"level": "1"}, "level"),
        ({"task": ""}, "task"),
        ({"task": "a\nb"}, "task"),
        ({"task": "x" * 501}, "task"),
        ({"app": "not a bundle"}, "app"),
        ({"timeout_s": 2}, "timeout_s"),
        ({"timeout_s": 1000}, "timeout_s"),
        ({"extra": 1}, "unknown keys"),
        ({"check": []}, "at least one"),
        ({"check": [{"kind": "nope"}]}, "unknown kind"),
        ({"check": [{"kind": "frontmost_app", "bundle": "x"}]}, "unknown keys"),
        ({"setup": [{"step": "rm_rf"}]}, "unknown step"),
        ({"setup": {"step": "sleep"}}, "list of tables"),
        ({"tags": ["Has Space"]}, "tags"),
        ({"needs": "x"}, "needs"),
        ({"notes": 3}, "notes"),
        ({"paraphrases": "x"}, "paraphrases"),
        ({"paraphrases": ["a\nb"]}, "paraphrases"),
        ({"holdout": [""]}, "holdout"),
        ({"paraphrases": ["Open Calculator"]}, "differ"),
        ({"paraphrases": ["Message {person}"]}, "placeholders"),
        ({"vars": {"person": "Sam"}}, "not used"),
        ({"vars": {"Bad": "x"}, "task": "{Bad}"}, "vars"),
        ({"vars": {"person": 3}, "task": "Text {person}"}, "vars"),
    ],
)
def test_invalid(change: dict[str, Any], msg: str) -> None:
    with pytest.raises(ScenarioError, match=msg):
        parse_scenario({**BASE, **change}, "x.toml", **KINDS)


def test_load_dir_rejects_duplicates_and_bad_toml(tmp_path: Path) -> None:
    body = 'id = "a"\nlevel = 1\ntask = "t"\napp = "com.x"\n'
    body += '[[check]]\nkind = "app_running"\nbundle_id = "com.x"\n'
    (tmp_path / "a.toml").write_text(body)
    (tmp_path / "b.toml").write_text(body)
    with pytest.raises(ScenarioError, match="duplicate"):
        load_dir(tmp_path, **KINDS)
    (tmp_path / "b.toml").write_text("id = ")
    with pytest.raises(ScenarioError, match="TOML"):
        load_dir(tmp_path, **KINDS)


def test_select() -> None:
    found = load(ROOT / "tests/live/scenarios")
    assert {s.level for s in select(found, levels=[2])} == {2}
    assert [s.id for s in select(found, ids=["l1-new-tab"])] == ["l1-new-tab"]
    assert all("youtube" in s.tags for s in select(found, tags=["youtube"]))
    with pytest.raises(ScenarioError, match="unknown"):
        select(found, ids=["nope"])


def test_wordings_and_vars() -> None:
    s = parse_scenario(
        {
            **BASE,
            "task": "Reply to {person}",
            "paraphrases": ["Answer {person}'s message"],
            "holdout": ["write back to {person}"],
            "vars": {"person": "Sam Lee"},
        },
        "x.toml",
        **KINDS,
    )
    assert s.render(s.task) == "Reply to Sam Lee"
    assert s.wordings() == [("task", "Reply to Sam Lee")]
    assert [w for w, _ in s.wordings("paraphrases")] == ["task", "p1"]
    assert s.wordings("holdout") == [("h1", "write back to Sam Lee")]
    assert len(s.wordings("all")) == 3
    with pytest.raises(ScenarioError, match="wording"):
        s.wordings("nope")


def test_select_skips_missing_needs() -> None:
    found = load(ROOT / "tests/live/scenarios")
    bare = select(found, have=[])
    assert bare and all(not s.needs for s in bare)
    assert len(select(found)) == len(found)


def test_cli_wordings_expand_ids() -> None:
    from hclive.cli import wordings

    found = load(ROOT / "tests/live/scenarios")
    ids = [s.id for s in wordings(found[:1], "all")]
    assert ids[0] == found[0].id and all(i.startswith(found[0].id + "~") for i in ids[1:])
