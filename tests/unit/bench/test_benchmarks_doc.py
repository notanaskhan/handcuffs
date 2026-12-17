"""F139 feature step 5: docs/benchmarks.md has a launch bench entry with date, machine, macOS and versions."""

import re

from unit.bench.support import ROOT, ROW_IDS

from launchbench.profile import LABEL  # isort: skip

DOC = ROOT / "docs/benchmarks.md"


def entry() -> str:
    text = DOC.read_text(encoding="utf-8")
    match = re.search(r"^## \d{4}-\d{2}-\d{2} · launch bench \(F139\)\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match, "docs/benchmarks.md needs a '## YYYY-MM-DD · launch bench (F139)' entry (paste launch.md)"
    return match.group(0)


def test_entry_has_label_date_machine_macos_and_versions() -> None:
    text = entry()
    assert f"> {LABEL}" in text
    assert re.search(r"^- generated_at: \d{4}-\d{2}-\d{2}T", text, re.M)
    assert re.search(r"^- commit: [0-9a-f]{40}$", text, re.M)
    assert re.search(r"^- machine: .+, \d+ cores, ", text, re.M)
    assert re.search(r"^- macOS: \d+", text, re.M)
    assert re.search(r"^- versions: python \d[\d.]*, httpx \d[\d.]*, hc \d[\d.]*$", text, re.M)
    assert re.search(r"^- load: ", text, re.M)


def test_entry_has_a_line_for_every_row() -> None:
    text = entry()
    assert all(f"| {row_id} |" in text for row_id in ROW_IDS)
