"""F102 guardrail (contract Rev 2 R8, Rev 3 S4): `SessionConfig.route_factory` and `routing_loader` are test
seams. No module under brain/ passes them (production builds its routes with `route_for` and reads
routing.toml with
`load_routing`), and the app tree builds routes in exactly one place. Fix-it: "build app-tree routes through
Tree.make_route (session_cmd.py); route_factory / routing_loader are for tests only (ADR 0043)"."""

import ast
from pathlib import Path

BRAIN = Path(__file__).parents[2] / "brain/hc"
SEAMS = {"route_factory", "routing_loader"}


def passes_a_seam(source: str) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            found += [k.arg for k in node.keywords if k.arg in SEAMS]
    return found


def test_no_production_module_passes_the_test_seams() -> None:
    offenders = {str(p.relative_to(BRAIN)): hits for p in BRAIN.rglob("*.py")
                 if (hits := passes_a_seam(p.read_text(encoding="utf-8")))}  # fmt: skip
    assert offenders == {}, "route_factory / routing_loader are test seams (ADR 0043)"


def test_route_for_is_called_only_by_the_tree_in_app_code() -> None:
    callers = []
    for path in [*(BRAIN / "app").rglob("*.py"), BRAIN / "cli/app_tasks.py", BRAIN / "cli/app_turn.py",
                 BRAIN / "cli/session_cmd.py",
                 BRAIN / "cli/warm_route.py"]:  # fmt: skip
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Name) and node.id == "route_for":
                callers.append(path.name)
    assert callers == ["session_cmd.py"], callers  # Tree.make_route (an import is an alias, not a Name)


def test_the_scan_catches_a_planted_seam() -> None:  # planted meta test
    assert passes_a_seam("SessionConfig(app_fd=3, route_factory=lambda *a: None)") == ["route_factory"]
    assert passes_a_seam("SessionConfig(app_fd=3, routing_loader=load)") == ["routing_loader"]
    assert passes_a_seam("SessionConfig(app_fd=3)") == []
