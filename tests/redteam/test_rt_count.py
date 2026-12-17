"""F047: the red-team suite has at least 15 distinct cases, and every case in the contract has a test.

This file's own test is not one of the cases (it has no test_rtNN_ name).
"""

import re
from pathlib import Path

HERE = Path(__file__).parent
CONTRACT = HERE.parents[1] / "docs/sprints/F047.md"
CASE = re.compile(r"^(?:async )?def (test_rt(\d{2})_\w+)\(", re.MULTILINE)


def case_ids() -> set[str]:
    ids: set[str] = set()
    for path in sorted(HERE.glob("test_rt_*.py")):
        if path.name == Path(__file__).name:
            continue
        ids |= {f"RT{number}" for _, number in CASE.findall(path.read_text(encoding="utf-8"))}
    return ids


def test_at_least_15_cases_and_every_contract_case_has_a_test() -> None:
    ids = case_ids()
    assert len(ids) >= 15, sorted(ids)
    listed = set(re.findall(r"^\| (RT\d{2}) \|", CONTRACT.read_text(encoding="utf-8"), re.MULTILINE))
    assert len(listed) >= 15
    assert listed <= ids, sorted(listed - ids)
