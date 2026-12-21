"""F188 test step 7 (contract D8): spec S-2 and plan 4.6 state the new label defaults; ADR 0055 § 3 built."""

from pathlib import Path

DOCS = Path(__file__).parents[2] / "docs"


def _s2() -> str:
    line = next(
        x for x in (DOCS / "spec.md").read_text(encoding="utf-8").splitlines() if x.startswith("- S-2 ")
    )
    return line


def test_spec_s2_states_the_built_in_labels() -> None:
    assert (
        "The built-in profile has Reads, Types, Sends and Spends on, Sends and Spends behind one tap (S-4); "
        "a profile can turn either off (deny)."
    ) in _s2()


def test_plan_4_6_states_the_built_in_labels() -> None:
    plan = (DOCS / "plan.md").read_text(encoding="utf-8")
    section = plan[plan.index("### 4.6 Agent profile") :]
    assert "the built-in profile and `CLI_RUN_PROFILE` have all four on" in section[:4000]


def test_adr_0055_section_3_is_built_and_lists_the_residuals() -> None:
    adr = (DOCS / "decisions" / "0055-smooth-by-default.md").read_text(encoding="utf-8")
    section = adr[adr.index("### 3. Labels") : adr.index("### 4.")]
    assert "built (F188)" in section
    for word in ("order", "book", "upgrade", "trial", "reserve", "Spends off denies get wider"):
        assert word in adr, word
