"""F192 guardrails (features.json steps 8 and 12; § 3.1 rows 8 and 12):
- the confusables data, the look-alike step and the resolver never reach the network or a subprocess;
- `hc.safety` may import the catalog only as a value (`hc.core.catalog`), never the session, the transport,
  the server, the CLI or the providers (replaces F191's `test_safety_does_not_import_catalog`, F191 R6);
- only hard_deny, the session's catalog step and the turn end call `launch_resolve.resolve` /
  `launch_resolution`; `launch_candidates` is gone;
- prompts, providers, decide and telemetry never import the catalog, the resolver or the launch rules;
- the one store of `ctx` in launch_catalog.prepare is exactly `replace(session.ctx, catalog=catalog)`."""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2]
HC = ROOT / "brain/hc"
NO_NETWORK = ("safety/confusables.py", "safety/lookalike.py", "safety/launch_resolve.py",
              "safety/launch_rules.py")  # fmt: skip
NETWORK = ("urllib", "http", "socket", "subprocess", "requests", "httpx", "ssl", "asyncio.subprocess")
SAFETY_BANNED = ("hc.session", "hc.wire", "hc.server", "hc.cli", "hc.providers", "hc.app", "hc.act")
RESOLVER_SITES = frozenset({"safety/hard_deny.py", "session/launch_catalog.py", "session/step_end.py"})
MODEL_SIDE = ("prompts", "providers", "decide", "telemetry")
LAUNCH_MODULES = ("hc.core.catalog", "hc.safety.launch_resolve", "hc.safety.lookalike",
                  "hc.safety.launch_rules",
                  "hc.safety.confusables", "hc.session.launch_catalog")  # fmt: skip


def imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found |= {f"{node.module}.{a.name}" for a in node.names}
    return found


def _hits(names: set[str], banned: tuple[str, ...]) -> set[str]:
    return {n for n in names if any(n == b or n.startswith(b + ".") for b in banned)}


def test_confusables_never_fetched() -> None:
    for rel in NO_NETWORK:
        assert _hits(imports(HC / rel), NETWORK) == set(), rel
        text = (HC / rel).read_text(encoding="utf-8")
        assert "https://" not in text.replace(
            "https://www.unicode.org/Public/18.0.0/security/confusables.txt", ""
        )


def test_safety_imports_only_the_catalog_value() -> None:
    for path in sorted((HC / "safety").rglob("*.py")):
        found = imports(path)
        assert _hits(found, SAFETY_BANNED) == set(), path.relative_to(HC)
        catalog = {n for n in found if n.startswith("hc.core.catalog")}
        assert catalog <= {"hc.core.catalog", "hc.core.catalog.AppCatalog", "hc.core.catalog.CatalogApp",
                           "hc.core.catalog.fold", "hc.core.catalog.scrub_name"}, path  # fmt: skip


def _called(tree: ast.AST, name: str) -> bool:
    calls = (n for n in ast.walk(tree) if isinstance(n, ast.Call))
    return any(name in (getattr(n.func, "attr", None), getattr(n.func, "id", None)) for n in calls)


def test_only_launch_target_resolves() -> None:
    callers = set()
    for path in sorted(HC.rglob("*.py")):
        rel = path.relative_to(HC).as_posix()
        text = path.read_text(encoding="utf-8")
        assert "launch_candidates" not in text, rel
        if _called(ast.parse(text), "launch_resolution"):
            callers.add(rel)
    assert callers <= RESOLVER_SITES and "safety/hard_deny.py" in callers


def test_prompts_never_import_the_catalog_or_resolver() -> None:
    for package in MODEL_SIDE:
        for path in sorted((HC / package).rglob("*.py")):
            assert _hits(imports(path), LAUNCH_MODULES) == set(), path.relative_to(HC)


def test_the_catalog_store_is_pinned() -> None:
    tree = ast.parse((HC / "session/launch_catalog.py").read_text(encoding="utf-8"))
    stores = [n for n in ast.walk(tree) if isinstance(n, ast.Assign)
              and any(isinstance(t, ast.Attribute) and t.attr == "ctx" for t in n.targets)]  # fmt: skip
    assert [ast.unparse(n) for n in stores] == ["session.ctx = replace(session.ctx, catalog=catalog)"]


def test_resolve_is_imported_only_by_hard_deny() -> None:
    users = [p.relative_to(HC).as_posix() for p in sorted(HC.rglob("*.py"))
             if "hc.safety.launch_resolve.resolve" in imports(p)]  # fmt: skip
    assert users == ["safety/hard_deny.py"]
