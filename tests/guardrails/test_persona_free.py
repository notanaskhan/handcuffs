"""F108 guardrail (spec B-20, CLAUDE.md "personality never goes into the planner prompt"): outside
`hc/agents/`, no code under brain/hc names `personality` at all: no attribute, keyword, name, argument or
string constant. Only hc.agents reads it (later: agents.persona for speech, chat and confirm wording)."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
HC = ROOT / "brain/hc"
WORD = "personality"
FIX = (
    "personality is read only in hc.agents (spec B-20): it must never reach the planner prompt or a "
    "safety decision. Fix: route wording through hc.agents (agents.persona) and pass the planner only "
    "agents.planner_view(profile)"
)


def violations(source: str, rel: str) -> list[str]:
    """One `<file>:<line>: <what>. <fix>` per use of `personality` in this source."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and node.attr == WORD:
            found.append((node.lineno, "attribute .personality"))
        elif isinstance(node, ast.keyword) and node.arg == WORD:
            found.append((node.value.lineno, "keyword personality="))
        elif isinstance(node, ast.Name) and node.id == WORD:
            found.append((node.lineno, "name personality"))
        elif isinstance(node, ast.arg) and node.arg == WORD:
            found.append((node.lineno, "argument personality"))
        elif isinstance(node, ast.Constant) and node.value == WORD:
            found.append((node.lineno, 'string "personality"'))
        elif isinstance(node, (ast.ImportFrom, ast.Import)) and any(a.name == WORD for a in node.names):
            found.append((node.lineno, "import personality"))
    return [f"{rel}:{line}: {what}. {FIX}" for line, what in sorted(found)]


def scan(root: Path = HC) -> list[str]:
    out: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if rel.parts[0] == "agents":
            continue
        out += violations(path.read_text(encoding="utf-8"), f"brain/hc/{rel.as_posix()}")
    return out


def test_clean_tree_names_personality_only_in_agents() -> None:
    assert scan() == []


@pytest.mark.parametrize(
    "source",
    [
        "def f(p):\n    return p.personality\n",
        "build(specialty=p.specialty_prompt, personality=x)\n",
        "personality = 1\n",
        "def f(personality):\n    pass\n",
        "getattr(p, 'personality')\n",
        "from hc.agents import personality\n",
    ],
)
@pytest.mark.parametrize("where", ["prompts/planner.py", "session/run_once.py", "safety/gate.py"])
def test_mutations_fail_with_the_fix_it(source: str, where: str) -> None:
    found = violations(source, f"brain/hc/{where}")
    assert found and all(FIX in line and line.startswith(f"brain/hc/{where}:") for line in found)


def test_docstrings_may_mention_the_word() -> None:
    assert (
        violations('"""Personality never reaches this module; personality is elsewhere."""\n', "x.py") == []
    )


def test_mutated_tree_is_caught(tmp_path: Path) -> None:
    (tmp_path / "prompts").mkdir()
    (tmp_path / "agents").mkdir()
    (tmp_path / "prompts" / "planner.py").write_text("x = profile.personality\n", encoding="utf-8")
    (tmp_path / "agents" / "profile.py").write_text("personality: str = ''\n", encoding="utf-8")
    assert [line.split(":")[0] for line in scan(tmp_path)] == ["brain/hc/prompts/planner.py"]
