"""ADR 0081 item 8 (docs/general-agent.md § 2): the generality lint over the planner / executor, verifier and
safety gate, with planted cases so the scan can't silently go blind."""

from guardrails.generality import EXCEPTIONS, FIX, ROOT, files, scan_python, scan_toml, violations


def test_the_real_tree_names_no_app_site_or_point() -> None:
    found = violations()
    assert found == [], "\n".join([*found, FIX])


def test_the_scope_is_not_empty() -> None:
    rels = {p.relative_to(ROOT).as_posix() for p in files()}
    assert "brain/hc/cu/loop.py" in rels and "brain/hc/safety/stages.py" in rels
    assert "brain/hc/session/step_check.py" in rels


def test_planted_app_names_bundle_ids_urls_domains_and_points_are_caught() -> None:
    source = '''
"""Docstrings may say Safari, com.apple.Safari or https://x.com."""
A = "press Return in Chrome"
B = "com.tinyspeck.slackmacgap"
C = "https://mail.example.org/inbox"
D = "chatgpt.com"
POINT = (512, 384)
SMALL = (1, 2)
'''
    tokens = [t for _, _, t in scan_python(source, "x.py")]
    assert tokens == [
        "Chrome",
        "com.tinyspeck.slackmacgap",
        "https://",
        "example.org",
        "chatgpt.com",
        "point(512, 384)",
    ]
    assert [t for _, _, t in scan_toml('editors = ["com.apple.TextEdit"]\n', "x.toml")] == [
        "com.apple.TextEdit"
    ]


def test_every_exception_has_a_reason_and_a_real_file() -> None:
    for (rel, _), reason in EXCEPTIONS.items():
        assert reason.strip() and (ROOT / rel).exists(), rel


def test_nothing_in_the_gate_keys_on_the_page_site() -> None:
    """ADR 0081 items 3 and 6: the hit facts' `site` (protocol v1.19) is carried, never decided on, so an
    unreadable URL can't change a verdict either way."""
    for path in sorted((ROOT / "brain/hc/safety").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert '"site"' not in text and "'site'" not in text and ".site" not in text, path
