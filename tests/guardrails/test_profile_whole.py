"""F108 security review (LOW 2): under prompts/, safety/ and session/, a whole Profile is never converted to
text or a dict: that would carry personality (and notes) without naming them, so test_persona_free alone
couldn't see it. Also banned there: `fields()`, pickling (`pickle`, `__getstate__`/`__reduce__`), the
`copy` module, and `getattr` on a profile with a computed name (F108 security re-check). Only the listed
names may be imported from hc.agents there; session needs the Profile type and the built-in profile for
`labels_for`. `Profile.personality` and `Profile.notes` are also `repr=False` (backstop for a profile
held under a name this scan doesn't recognise).

Known limit (AST): a profile held in a variable whose name doesn't contain "profile" is not recognised in
an f-string or str()/repr() call; repr=False keeps personality and notes out of those anyway."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
HC = ROOT / "brain/hc"
GUARDED = {
    "prompts": {"planner_view"},
    "safety": {"planner_view"},
    "session": {"planner_view", "Profile", "CLI_PROFILE"},
}
CONVERTERS = {"to_dict", "to_json", "asdict", "astuple", "fields"}
# (module, argument name) -> why a `fields(...)` call there never sees a profile.
FIELDS_SITES = {
    (
        "brain/hc/safety/ticket_registry.py",
        "approved",
    ): "checks a confirm approval's exact field tuple (F037)",
}
BANNED_MODULES = {"pickle", "copy"}  # pickling or copying a profile carries every field
COPIERS = {"copy", "deepcopy"}
TEXT_CALLS = {"str", "repr", "format", "print", "ascii"}
FIX = (
    "a whole Profile must not be converted or formatted here (it carries personality, spec B-20). Fix: "
    "pass only agents.planner_view(profile) or the single fields you need (labels via labels_for)"
)


def _is_profile(node: ast.expr) -> bool:
    """A name or attribute that holds a profile (`profile`, `self.profile`, `CLI_PROFILE`)."""
    if isinstance(node, ast.Name):
        return "profile" in node.id.lower()
    return isinstance(node, ast.Attribute) and "profile" in node.attr.lower()


def _called(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    return func.attr if isinstance(func, ast.Attribute) else ""


def _module_call(node: ast.Call, modules: set[str]) -> bool:
    """`pickle.dumps(...)`, `copy.deepcopy(...)`: a call on one of these modules by name."""
    func = node.func
    return isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in modules


def _fields_site(node: ast.Call, rel: str) -> bool:
    arg = node.args[0] if node.args else None
    return isinstance(arg, ast.Name) and (rel, arg.id) in FIELDS_SITES


def violations(source: str, rel: str, package: str) -> list[str]:
    allowed = GUARDED[package]
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("hc.agents"):
            found += [
                (node.lineno, f"imports {a.name} from hc.agents") for a in node.names if a.name not in allowed
            ]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in BANNED_MODULES:
            found.append((node.lineno, f"imports from {node.module}"))
        elif isinstance(node, ast.Import):
            found += [
                (node.lineno, "imports hc.agents") for a in node.names if a.name.startswith("hc.agents")
            ]
            found += [(node.lineno, f"imports {a.name}") for a in node.names if a.name in BANNED_MODULES]
        elif isinstance(node, ast.Attribute) and node.attr in ("__getstate__", "__reduce__", "__reduce_ex__"):
            found.append((node.lineno, f"uses {node.attr}"))
        elif isinstance(node, ast.Call):
            called = _called(node)
            copier = isinstance(node.func, ast.Name) and called in COPIERS
            listed = called == "fields" and _fields_site(node, rel)
            if (called in CONVERTERS and not listed) or copier or _module_call(node, BANNED_MODULES):
                found.append((node.lineno, f"calls {called}"))
            elif (
                called == "getattr"
                and node.args
                and _is_profile(node.args[0])
                and not (len(node.args) > 1 and isinstance(node.args[1], ast.Constant))
            ):
                found.append((node.lineno, "getattr of a profile with a computed name"))
            elif called in TEXT_CALLS and any(_is_profile(arg) for arg in node.args):
                found.append((node.lineno, f"{called}() of a profile"))
            elif (
                called == "format"
                and isinstance(node.func, ast.Attribute)
                and any(_is_profile(k.value) for k in node.keywords)
            ):
                found.append((node.lineno, "format() of a profile"))
        elif isinstance(node, ast.FormattedValue) and _is_profile(node.value):
            found.append((node.lineno, "formats a profile in an f-string"))
    return [f"{rel}:{line}: {what}. {FIX}" for line, what in sorted(found)]


def scan(root: Path = HC) -> list[str]:
    out: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if rel.parts[0] in GUARDED:
            out += violations(path.read_text(encoding="utf-8"), f"brain/hc/{rel.as_posix()}", rel.parts[0])
    return out


def test_clean_tree_never_converts_a_whole_profile() -> None:
    assert scan() == []


@pytest.mark.parametrize(
    "source",
    [
        'line = f"Agent: {profile}"\n',
        "body = json.dumps(to_dict(p))\n",
        "from hc.agents import to_json\n",
        "from hc.agents.schema import to_dict\n",
        "import hc.agents.schema\n",
        "x = dataclasses.asdict(self.profile)\n",
        "x = str(profile)\n",
        "x = repr(CLI_PROFILE)\n",
        'x = "{}".format(profile)\n',
        'x = "{p}".format(p=profile)\n',
        "names = [f.name for f in dataclasses.fields(profile)]\n",
        "names = fields(p)\n",
        "state = profile.__getstate__()\n",
        "import pickle\n",
        "blob = pickle.dumps(p)\n",
        "from pickle import dumps\n",
        "twin = copy.copy(p)\n",
        "twin = copy.deepcopy(p)\n",
        "from copy import deepcopy\n",
        "value = getattr(profile, name)\n",
        "value = getattr(self.profile, key, None)\n",
    ],
)
@pytest.mark.parametrize("package", ["prompts", "safety", "session"])
def test_whole_profile_mutations_fail_with_the_fix_it(source: str, package: str) -> None:
    found = violations(source, f"brain/hc/{package}/x.py", package)
    assert found and all(FIX in line for line in found)


def test_session_may_use_the_profile_type_and_its_fields() -> None:
    source = (
        "from hc.agents import CLI_PROFILE, Profile, planner_view\n"
        "def f(profile: Profile) -> str:\n"
        "    return f'{profile.id} {planner_view(profile).specialty}'\n"
        "x = labels_for(CLI_PROFILE, agent)\n"
    )
    assert violations(source, "brain/hc/session/x.py", "session") == []
    assert violations("from hc.agents import Profile\n", "brain/hc/prompts/x.py", "prompts")


def test_literal_getattr_and_other_objects_stay_allowed() -> None:
    source = (
        "a = getattr(profile, 'labels')\n"
        "b = getattr(stage, name, None)\n"
        "def __deepcopy__(self, memo): raise TypeError\n"
    )
    assert violations(source, "brain/hc/safety/x.py", "safety") == []
