"""F108: the Phase 1 core fields (schema 1) migrate to schema 2; the built-in CLI profile is that migration
and the session's run labels come from it, unchanged in value."""

import os
from pathlib import Path

from hc.agents import CLI_PROFILE, ProfileLabels, ProfileStore, loads, parse_profile
from hc.agents.builtin import CLI_V1
from hc.agents.migrate import MIGRATIONS, SCHEMA_VERSION, v1_to_v2
from hc.safety.labels import Labels
from hc.session.observe_once import OBSERVE_AGENT, OBSERVE_LABELS
from hc.session.profile_labels import labels_for
from hc.session.session import CLI_RUN_PROFILE, RUN_AGENT
from unit.agents.support import AID, refused

V1 = {
    "schema": 1,
    "id": AID,
    "name": "Ada",
    "allowed_apps": ["com.apple.Notes"],
    "labels": {"sends": True},
    "specialty_prompt": "Use shortcuts.",
}


def test_v1_to_v2_adds_exactly_the_documented_defaults() -> None:
    assert v1_to_v2(dict(V1)) == {
        "schema": 2,
        "id": AID,
        "name": "Ada",
        "allowed_apps": ["com.apple.Notes"],
        "labels": {"sends": True},
        "specialty_prompt": "Use shortcuts.",
        "avatar": "default",
        "colour": "#4f7cff",
        "voice": None,
        "personality": "",
        "models": {"planner": None, "decisions": None, "stt": None},
        "notes": "",
    }


def test_every_migration_step_output_validates_as_the_next_version() -> None:
    assert SCHEMA_VERSION == 3 and set(MIGRATIONS) == {1, 2}
    migrated = MIGRATIONS[1](dict(V1))
    assert migrated["schema"] == 2
    assert parse_profile(migrated, file_id=AID) == parse_profile(V1, file_id=AID)


def test_v1_loads_with_v2_defaults_and_label_defaults() -> None:
    p = parse_profile(V1, file_id=AID)
    assert p.labels == ProfileLabels(reads=True, types=True, sends=True, spends=False)
    assert (p.avatar, p.personality, p.notes) == ("default", "", "")


def test_v1_rejects_v2_only_fields() -> None:
    for field, value in [("personality", "x"), ("models", {}), ("avatar", "fox"), ("notes", "")]:
        refused({**V1, field: value}, "agent profile: unknown field")


def test_loading_v1_never_rewrites_the_file_and_save_writes_v2(tmp_path: Path) -> None:
    folder = tmp_path / "agents"
    folder.mkdir(mode=0o700)
    path = folder / f"{AID}.json"
    raw = b'{"schema": 1, "id": "agt_ada", "name": "Ada"}\n'
    path.write_bytes(raw)
    os.chmod(path, 0o600)
    before = path.stat().st_mtime_ns
    store = ProfileStore(folder)
    profile = store.load(AID)
    assert path.read_bytes() == raw and path.stat().st_mtime_ns == before
    store.save(profile)
    assert loads(path.read_bytes())["schema"] == 3  # F053: schema 3 is written


def test_builtin_cli_profile_is_the_migrated_phase1_core() -> None:
    assert CLI_V1["schema"] == 1
    assert parse_profile(v1_to_v2(dict(CLI_V1)), file_id="agt_cli") == CLI_PROFILE
    assert (CLI_PROFILE.id, CLI_PROFILE.name, CLI_PROFILE.allowed_apps) == ("agt_cli", "cli", ())
    assert CLI_PROFILE.labels == ProfileLabels(reads=True, types=True, sends=True, spends=True)  # F188
    assert CLI_PROFILE.specialty_prompt == ""


def test_session_run_labels_come_from_the_builtin_profile_unchanged_in_value() -> None:
    expected = Labels(agent=RUN_AGENT, reads=True, types=True, sends=True, spends=True)  # F188
    assert expected == CLI_RUN_PROFILE
    assert labels_for(CLI_PROFILE, RUN_AGENT) == CLI_RUN_PROFILE


def test_observe_agent_and_labels_match_the_builtin() -> None:
    assert (OBSERVE_AGENT.id, OBSERVE_AGENT.name) == (CLI_PROFILE.id, CLI_PROFILE.name)
    granted = {n for n in ("reads", "types", "sends", "spends") if getattr(OBSERVE_LABELS, n)}
    builtin = {n for n in ("reads", "types", "sends", "spends") if getattr(CLI_PROFILE.labels, n)}
    assert granted == {"reads"} and granted <= builtin
