"""F092 guardrails: the gate stays independent of providers, decision checks can't act, questions come from
one helper, and the session sets the gate's checks in one place.

1. safety imports only the decide interface (DECIDE_INTERFACE), never decide.model (it imports providers);
   importing the gate, its stages, risk_model and the interface loads no hc.providers module at all.
2. hc/decide and prompts/decision* never name submit, dispatch, Dispatcher, TicketIssuer or Act.
3. Question types are built only by decide/from_action.py and decide/addressed.py; `.args` is read under
   hc/decide only in from_action.py (the one helper).
4. `checks=` reaches a GateContext only in Session.__init__ (the pre-built context); nothing replaces it.
"""

import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
HC = ROOT / "brain/hc"
DECIDE_INTERFACE = frozenset(
    {"hc.decide", "hc.decide.verdict", "hc.decide.question", "hc.decide.checks", "hc.decide.from_action"}
)
FIX_IMPORT = "Fix: safety may import only the decide interface (decide.checks, never decide.model)"
NEVER_ACT = frozenset({"submit", "submit_confirmed", "dispatch", "dispatch_confirmed", "Dispatcher",
                       "TicketIssuer", "Act", "ActBody", "issue"})  # fmt: skip
QUESTIONS = frozenset(
    {"DecisionQuestion", "AddressedQuestion", "StepQuestion", "StaleQuestion", "GrantQuestion"}
)
BUILDERS = frozenset({"brain/hc/decide/from_action.py", "brain/hc/decide/addressed.py"})


def _trees(root: Path, sub: str = "") -> list[tuple[str, ast.AST]]:
    base = root / "brain/hc" / sub
    return [(p.relative_to(root).as_posix(), ast.parse(p.read_text(encoding="utf-8")))
            for p in sorted(base.rglob("*.py"))]  # fmt: skip


def import_violations(root: Path) -> list[str]:
    out = []
    for rel, tree in _trees(root, "safety"):
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names
                                         if node.module == "hc.decide"]  # fmt: skip
            for name in names:
                if name.startswith("hc.decide") and name not in DECIDE_INTERFACE:
                    out.append(f"{rel}:{node.lineno}: imports {name}. {FIX_IMPORT}")
    return out


def test_safety_imports_only_the_decide_interface() -> None:
    assert import_violations(ROOT) == []


def test_a_planted_model_import_in_safety_is_flagged(tmp_path: Path) -> None:
    shutil.copytree(HC, tmp_path / "brain/hc", ignore=shutil.ignore_patterns("__pycache__"))
    gate = tmp_path / "brain/hc/safety/gate.py"
    gate.write_text(gate.read_text() + "\nfrom hc.decide.model import ModelDecider\n")
    found = import_violations(tmp_path)
    assert len(found) == 1 and "hc.decide.model" in found[0] and "Fix:" in found[0]


def test_importing_the_gate_and_the_decide_interface_loads_no_provider_code() -> None:
    code = (
        "import sys\n"
        "import hc.safety.gate, hc.safety.stages, hc.safety.risk_model\n"
        "import hc.decide.checks, hc.decide.from_action, hc.decide.question, hc.decide.verdict\n"
        "hc.safety.stages.default_stages()\n"
        "bad = sorted(m for m in sys.modules if m == 'hc.providers' or m.startswith('hc.providers.'))\n"
        "print(','.join(bad))\n"
    )
    env = {**os.environ, "PYTHONPATH": str(ROOT / "brain")}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True)
    assert done.stdout.strip() == ""


def _names(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.alias):
            found.add(node.asname or node.name.rsplit(".", 1)[-1])
    return found


def test_decision_code_never_names_an_action_path() -> None:
    files = _trees(ROOT, "decide") + [t for t in _trees(ROOT, "prompts") if "/decision" in t[0]]
    assert len(files) >= 10
    for rel, tree in files:
        assert not (_names(tree) & NEVER_ACT), f"{rel} names {sorted(_names(tree) & NEVER_ACT)}"


def test_questions_are_built_only_by_the_helpers() -> None:
    for rel, tree in _trees(ROOT):
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in QUESTIONS:
                assert rel in BUILDERS, f"{rel}:{node.lineno} builds {node.func.id}: use decide.from_action"


def test_action_args_are_read_under_decide_only_by_the_one_helper() -> None:
    for rel, tree in _trees(ROOT, "decide"):
        reads = [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "args"]
        assert not reads or rel == "brain/hc/decide/from_action.py", rel


def test_the_gate_checks_are_set_only_in_session_init() -> None:
    sites = []
    for rel, tree in _trees(ROOT):
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and any(k.arg == "checks" for k in node.keywords):
                func = ast.unparse(node.func)
                sites.append((rel, func))
    assert sites == [("brain/hc/session/session.py", "GateContext")], sites


COST_NAMES = ("flush_costs", "decision_cost", "hc.telemetry", "CostMeter")
COST_FIX = (
    "Fix: decide and safety only record a DecisionCall; pricing and spans run in the session's flush (F151)"
)


@pytest.mark.parametrize("sub", ["decide", "safety"])
def test_cost_work_never_runs_on_the_gate_path(sub: str) -> None:
    for path in sorted((HC / sub).rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        found = [name for name in COST_NAMES if name in source]
        assert not found, f"{path.relative_to(ROOT)} names {found}. {COST_FIX}"


def test_the_cost_names_are_real() -> None:
    sources = (HC / "session/session.py").read_text() + (HC / "session/decision_cost.py").read_text()
    assert all(name in sources for name in ("flush_costs", "decision_cost", "hc.telemetry", "CostMeter"))


@pytest.mark.parametrize("name", sorted(NEVER_ACT))
def test_the_act_names_are_real(name: str) -> None:
    """The names this guardrail bans exist on the action path, so the ban isn't vacuous."""
    sources = (
        " ".join(p.read_text() for p in (HC / "act").rglob("*.py")) + (HC / "session/session.py").read_text()
    )
    sources += (HC / "safety/tickets.py").read_text()
    assert name in sources
