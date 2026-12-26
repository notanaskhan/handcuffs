"""F136: one set of message directions everywhere (docs/sprints/F136.md, Rev 2 item 1).

Wire directions cover all 23 types (F053 v1.5) and are what plan.md section 3 states; the post-handshake
filters are the wire sets minus the hello trio. Brain, Swift and the plan table must agree;
protocol/CHANGELOG.md records the lockstep v1.1 bump.
"""

import re
from pathlib import Path
from typing import get_args

from hc.server import hello
from hc.wire import directions
from hc.wire.session import TypeName

ROOT = Path(__file__).parents[2]
PLAN = ROOT / "docs/plan.md"
CHANGELOG = ROOT / "protocol/CHANGELOG.md"
SWIFT_TYPES = ROOT / "app/Sources/HCProtocol/HCMessageType.swift"
SWIFT_VERSION = ROOT / "app/Sources/HCProtocol/ProtocolVersion.swift"
ALL = frozenset(get_args(TypeName))
TRIO = frozenset({"hello", "hello_ok", "hello_err"})


def plan_directions() -> dict[str, set[str]]:
    """type -> {"C→B", "B→C"} from the plan.md section 3 table; a marker in a row applies to what follows."""
    text = PLAN.read_text(encoding="utf-8")
    table = text.split("**Message types (v1).**", 1)[1].split("\n\n", 2)[1]
    out: dict[str, set[str]] = {}
    for row in table.splitlines()[2:]:
        cells = row.split("|")
        current = ""
        for marker, name in re.findall(r"(C→B|B→C|both)|`([a-z_]+)`", cells[1] + " " + cells[2]):
            if marker:
                current = marker
                continue
            out.setdefault(name, set()).update({"C→B", "B→C"} if current == "both" else {current})
    return out


def plan_types() -> set[str]:
    return set(plan_directions())


def swift_wire_sets() -> dict[str, frozenset[str]]:
    text = SWIFT_TYPES.read_text(encoding="utf-8")
    enum = text.split("public enum HCMessageType", 1)[1].split("\n}", 1)[0]
    raw = {case: value or case for case, value in re.findall(r'case (\w+)(?: = "(\w+)")?', enum)}
    sets = {}
    for name in ("clientToBrain", "brainToClient", "handshake"):
        found = re.search(rf"public static let {name}: Set<HCMessageType> = \[(.*?)\]", text, re.S)
        assert found, f"HCMessageType.{name} must be a literal set in HCMessageType.swift"
        sets[name] = frozenset(raw[case] for case in re.findall(r"\.(\w+)", found.group(1)))
    return sets


def test_wire_directions_cover_every_type_and_meet_only_at_heartbeat() -> None:
    assert directions.CLIENT_TO_BRAIN | directions.BRAIN_TO_CLIENT == ALL
    assert {"heartbeat"} == directions.CLIENT_TO_BRAIN & directions.BRAIN_TO_CLIENT
    assert plan_types() == ALL  # F102: the count follows the plan table, never a hard-coded number
    assert (
        len(ALL) == 40
    )  # F053 v1.5 (+2), F102 v1.7 (+2), F185 v1.9 (+2), F191 v1.12 (+2), v1.15 (+6), v1.23 (+3), v1.25 (+2)
    assert "bring_back" in directions.BRAIN_TO_CLIENT - directions.CLIENT_TO_BRAIN
    assert "bring_back_done" in directions.CLIENT_TO_BRAIN - directions.BRAIN_TO_CLIENT
    assert "listen_status" in directions.CLIENT_TO_BRAIN and "listen" in directions.BRAIN_TO_CLIENT
    assert "listen" not in directions.CLIENT_TO_BRAIN and "listen_status" not in directions.BRAIN_TO_CLIENT
    assert "arm_result" in directions.CLIENT_TO_BRAIN
    assert {"arm", "disarm"} <= directions.BRAIN_TO_CLIENT
    assert not {"arm", "disarm"} & directions.CLIENT_TO_BRAIN
    assert "arm_result" not in directions.BRAIN_TO_CLIENT


def test_post_handshake_filters_are_the_wire_sets_minus_the_hello_trio() -> None:
    assert directions.HANDSHAKE == TRIO
    assert directions.CLIENT_SESSION == directions.CLIENT_TO_BRAIN - TRIO
    assert directions.BRAIN_SESSION == directions.BRAIN_TO_CLIENT - TRIO
    assert len(directions.CLIENT_SESSION | directions.BRAIN_SESSION) == len(ALL) - 3
    assert not hasattr(hello, "CLIENT_TO_BRAIN")  # one home for the sets


def test_brain_sets_match_the_plan_table() -> None:
    plan = plan_directions()
    assert set(plan) == ALL
    assert {t for t, d in plan.items() if "C→B" in d} == directions.CLIENT_TO_BRAIN
    assert {t for t, d in plan.items() if "B→C" in d} == directions.BRAIN_TO_CLIENT
    assert plan["arm"] == plan["disarm"] == {"B→C"}
    assert plan["arm_result"] == {"C→B"}
    assert plan["bring_back"] == {"B→C"} and plan["bring_back_done"] == {"C→B"}


def test_swift_wire_sets_match_the_brain() -> None:
    swift = swift_wire_sets()
    assert swift["clientToBrain"] == directions.CLIENT_TO_BRAIN
    assert swift["brainToClient"] == directions.BRAIN_TO_CLIENT
    assert swift["handshake"] == directions.HANDSHAKE


def test_lockstep_minor_is_the_same_on_both_sides() -> None:
    # F058 renumber rule (contract Rev 2 R1): the two sides agree; v1.6 (mismatch, failed/stale) or later.
    swift = re.search(r"public static let minor = (\d+)\b", SWIFT_VERSION.read_text(encoding="utf-8"))
    assert swift is not None and int(swift.group(1)) == hello.PROTOCOL_MINOR
    assert hello.PROTOCOL_MINOR >= 6


def test_lockstep_minor_is_thirteen_on_both_sides() -> None:
    # pointer-click (v1.13): act_result.via; F191 (v1.12; v1.11 is F063's): apps / apps_result.
    # Renumber rule: docs/sprints/F062.md Rev 2 R1
    # (at merge, minor = merged main's + 1; everything moves together).
    assert hello.PROTOCOL_MINOR == 29
    assert re.search(r"public static let minor = 29\b", SWIFT_VERSION.read_text(encoding="utf-8"))


def test_changelog_records_the_v1_1_bump() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    section = text.split("## v1.1", 1)
    assert len(section) == 2, "protocol/CHANGELOG.md needs a '## v1.1' section (F136)"
    body = section[1].split("\n## ", 1)[0]
    for needle in ("arm_result", "lockstep", "brain→client", "reply_to"):
        assert needle in body, needle


def test_changelog_records_the_v1_2_bump() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    section = text.split("## v1.2", 1)
    assert len(section) == 2, "protocol/CHANGELOG.md needs a '## v1.2' section (F179)"
    body = section[1].split("\n## ", 1)[0]
    for needle in ("app_language", "minor 2", "null", "version_mismatch"):
        assert needle in body, needle


def test_changelog_records_the_v1_3_bump() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    section = text.split("## v1.3", 1)
    assert len(section) == 2, "protocol/CHANGELOG.md needs a '## v1.3' section (F049)"
    body = section[1].split("\n## ", 1)[0]
    for needle in ("arm_id", "expires_ns", "focus_fp", "replayed", "test_harness", "bring_forward_done"):
        assert needle in body, needle


def test_changelog_records_the_v1_5_bump() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    section = text.split("## v1.5", 1)
    assert len(section) == 2, "protocol/CHANGELOG.md needs a '## v1.5' section (F053)"
    body = section[1].split("\n## ", 1)[0]
    for needle in ("hold", "bring_back", "bring_back_done", "minor 5", "left_alone", "user_moved"):
        assert needle in body, needle


def test_changelog_records_the_v1_6_bump() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    section = text.split("## v1.6", 1)
    assert len(section) == 2, "protocol/CHANGELOG.md needs a '## v1.6' section (F058)"
    body = section[1].split("\n## ", 1)[0]
    for needle in ("minor 6", "mismatch", "stale", "failure_reason", "no_effect"):
        assert needle in body, needle


def test_changelog_records_the_v1_7_bump() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    section = text.split("## v1.7", 1)
    assert len(section) == 2, "protocol/CHANGELOG.md needs a '## v1.7' section (F102)"
    body = section[1].split("\n## ", 1)[0]
    for needle in ("listen", "listen_status", "lockstep", "minor 7", "max_duration", "utterance_id"):
        assert needle in body, needle
