"""docs/general-agent.md § 2 (ADR 0081 item 8): no app names, bundle ids, domains, URLs or fixed coordinates
in the planner / executor (brain/hc/cu), the verifier (the step outcome modules) or the safety gate
(brain/hc/safety), outside the protected-list policy files and the hints data file.

The scan reads code, not prose: every string constant that isn't a docstring (and every string in a scanned
TOML file), plus every two-int literal pair (a fixed point). A hit outside EXCEPTIONS fails, so a new app
patch can't land quietly; an exception names the file, the exact token and why it may stay (each one is also
listed in ADR 0081 with a recommendation).
"""

import ast
import re
import tomllib
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCOPE = ("brain/hc/cu", "brain/hc/safety", "brain/hc/engine")
VERIFIER = ("brain/hc/session/outcome.py", "brain/hc/session/outcome_log.py",
            "brain/hc/session/step_check.py", "brain/hc/session/step_end.py")  # fmt: skip
# The policy data that may name apps (security denials and protected lists, general-agent.md § 2), and the
# hints file. They aren't scanned.
POLICY_FILES = frozenset({"brain/hc/safety/rules/hard_deny.toml", "brain/hc/safety/rules/risk.toml",
                          "brain/hc/safety/rules/launch.toml", "brain/hc/safety/rules/policy.toml",
                          "brain/hc/cu/hints.toml"})  # fmt: skip
BRANDS = (
    "Apple Pay|Google Pay|PayPal|reCAPTCHA|hCaptcha|Raycast|Alfred|Microsoft|Claude|ChatGPT|Gemini|Copilot|"
    "Perplexity|Chrome|Chromium|Safari|Firefox|Brave|Opera|Vivaldi|Slack|WhatsApp|Telegram|Discord|Outlook|"
    "Gmail|Terminal|iTerm|VS ?Code|Xcode|1Password|Bitwarden|Dashlane|LastPass|KeePass|KeePassXC|Keychain|"
    "System Settings|System Preferences|Spotify|YouTube|TextEdit|Notion|Figma|Granola|Wikipedia|Google|"
    "Netflix|Amazon|Keynote|PowerPoint"
)
TOKEN = re.compile(
    rf"\b(?:{BRANDS})\b"
    r"|\b(?:com|org|net|io|dev|us|co|app)\.[a-z0-9-]+\.[A-Za-z0-9.-]+"  # a bundle id
    r"|https?://"  # a URL
    r"|\b[a-z0-9-]{2,}\.(?:com|org|net|ai|tv)\b"  # a domain
)
POINT_MIN = 10  # a literal pair of ints both >= this reads as a fixed screen point
EXCEPTIONS: dict[tuple[str, str], str] = {
    (
        "brain/hc/safety/grant.py",
        "*",
    ): "protected: the system-prompt process bundles (TCC, SecurityAgent, ...)",
    ("brain/hc/safety/risk_rules.py", "*"): "protected: the code floor of risk.toml's high-risk app and "
    "password-manager lists (a rules edit can't drop them)",
    ("brain/hc/safety/launch_rules.py", "System Settings"): "protected: the never-name floor's error text",
    ("brain/hc/safety/launch_rules.py", "Keychain"): "protected: the never-name floor's error text",
    ("brain/hc/safety/search_return.py", "*"): "protected: launchers (a Return there runs a command); "
    "recommendation: move to the policy data file",
    ("brain/hc/safety/omnibox_pins.py", "com.google.Chrome"): "app-specific: the probe-pinned address bar "
    "(an allow source); recommendation: replace with a general address-bar rule (the browser trial)",
    ("brain/hc/safety/rules/confirm.toml", "*"): "app-specific: the editors list for a typed line break; "
    "recommendation: replace with a general rule (a native document text area in a normal window)",
    ("brain/hc/safety/cu_body.py", "com.apple.finder"): "the wire app of a `files` step (the system file "
    "manager the client stands for); not a decision",
    ("brain/hc/safety/confusables.py", "https://"): "the Unicode data source the table was built from",
    ("brain/hc/safety/confusables.py", "unicode.org"): "the Unicode data source the table was built from",
    ("brain/hc/safety/unicode/confusables.pin.toml", "*"): "the pinned Unicode data source",
    ("brain/hc/cu/hints.py", "https://"): "the hints loader keeps only https examples",
    ("brain/hc/safety/spend.py", "com.example.Guard"): "an example.com placeholder app for the guard view",
}


def _docstrings(tree: ast.AST) -> set[int]:
    found = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and body:
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(k)
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def scan_python(source: str, rel: str) -> list[tuple[str, int, str]]:
    tree = ast.parse(source)
    skip = _docstrings(tree)
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            hits += [(rel, node.lineno, m.group(0)) for m in TOKEN.finditer(node.value)]
        if isinstance(node, ast.Tuple | ast.List) and len(node.elts) == 2:
            ints = [e.value for e in node.elts if isinstance(e, ast.Constant) and type(e.value) is int]
            if len(ints) == 2 and min(ints) >= POINT_MIN:
                hits.append((rel, node.lineno, f"point{tuple(ints)}"))
    return hits


def scan_toml(text: str, rel: str) -> list[tuple[str, int, str]]:
    return [(rel, 0, m.group(0)) for s in _strings(tomllib.loads(text)) for m in TOKEN.finditer(s)]


def files(root: Path = ROOT) -> Iterator[Path]:
    for scope in SCOPE:
        yield from sorted((root / scope).rglob("*.py"))
        yield from sorted((root / scope).rglob("*.toml"))
    for rel in VERIFIER:
        if (root / rel).exists():
            yield root / rel


def violations(root: Path = ROOT) -> list[str]:
    found = []
    for path in files(root):
        rel = path.relative_to(root).as_posix()
        if rel in POLICY_FILES:
            continue
        text = path.read_text(encoding="utf-8")
        hits = scan_toml(text, rel) if path.suffix == ".toml" else scan_python(text, rel)
        for _, line, token in hits:
            if (rel, token) in EXCEPTIONS or (rel, "*") in EXCEPTIONS:
                continue
            found.append(f"{rel}:{line}: {token!r}")
    return found


FIX = (
    "Fix (docs/general-agent.md § 2): describe the capability, not the app. App- or site-specific shortcuts "
    "go in brain/hc/cu/hints.toml (examples only, never a rule); security denials in the policy files. "
    "A real exception needs an entry in tests/guardrails/generality.py EXCEPTIONS with its reason and ADR."
)
