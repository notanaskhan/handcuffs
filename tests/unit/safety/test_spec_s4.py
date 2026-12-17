"""F137 test step 5: spec S-4 lists the grant class (the planner applies the text; red until then)."""

from pathlib import Path

SPEC = Path(__file__).parents[3] / "docs" / "spec.md"


def test_spec_s4_lists_the_grant_class() -> None:
    lines = SPEC.read_text(encoding="utf-8").splitlines()
    (start,) = [n for n, ln in enumerate(lines) if ln.startswith("- S-4 ")]
    end = next(n for n in range(start + 1, len(lines)) if not lines[n].startswith("  "))
    line = " ".join(lines[start:end])  # the bullet with its wrapped continuation lines
    assert "grant" in line
    for word in ("Allow", "Authorize", "Run", "Install", "Download", "Open"):
        assert word in line, word
