"""Release 3 reflex words (plan § 5 R3.3): hover menus, hovers, drags and slider values."""

import pytest

from hc.engine.resolve import heard


@pytest.mark.parametrize(("said", "kind", "name", "text"), [
    ("open the Products menu and click Pricing", "hover_menu", "Products", "Pricing"),
    ("open Products menu then select Features", "hover_menu", "Products", "Features"),
    ("hover over the Company menu", "hover", "Company", None),
    ("drag Alpha task onto Delta task", "drag", "Alpha task", "Delta task"),
    ("drag report.txt to the Bin", "drag", "report.txt", "Bin"),
    ("set the volume to 30%", "choose", "volume", "30%"),
    ("volume to 30 percent", "choose", "volume", "30%"),
    ("turn the volume to max", "choose", "volume", "max"),
    ("set price max to 200", "choose", "price max", "200"),
])  # fmt: skip
def test_motion_words(said: str, kind: str, name: str, text: str | None) -> None:
    got = heard(said)
    assert got is not None and (got.kind, got.name, got.text) == (kind, name, text)


@pytest.mark.parametrize("said", [
    "move the meeting to Friday",  # never a drag: the planner's
    "drag it and drop it somewhere and then click Save",
    "go to github",
    "move it to the top",
])  # fmt: skip
def test_not_motions(said: str) -> None:
    got = heard(said)
    assert got is None or got.kind not in ("drag", "hover", "hover_menu")
