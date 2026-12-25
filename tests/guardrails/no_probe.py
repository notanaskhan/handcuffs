"""Guardrail (F089 evaluator delta): only `hc check` probes. Under brain/hc/session and brain/hc/cli, no file
other than session/check_once.py and cli/check_cmd.py may import `hc.providers.probe` (in any form) or
name `probe_latency` (a name, an attribute or a `getattr` string). So `hc run` start can't probe, even
through a direct import that a module-attribute spy in a test would miss.

F095 extends it to speech: until the audio wire feature adds an ALLOWED entry, nothing under session/ or cli/
imports `hc.audio` (in any form) or names `transcribe` / `transcribe_utterance`. `hc run` and `hc check`
never send an STT request (there is no audio, and a probe would cost money).

ADR 0088 (the audio wire feature): `session/cloud_voice.py` may import exactly `hc.audio.cloud` (the app
tree's streaming speech session, which checks Private mode itself); the transcribe names stay banned there.
"""

import ast
from pathlib import Path

ALLOWED = frozenset({"brain/hc/session/check_once.py", "brain/hc/cli/check_cmd.py"})
PACKAGES = ("brain/hc/session", "brain/hc/cli")
MODULE = "hc.providers.probe"
NAME = "probe_latency"
FIX = "Fix: only `hc check` (session/check_once.py) probes; read cached results via providers.latency"
STT_MODULE = "hc.audio"
STT_NAMES = frozenset({"transcribe", "transcribe_utterance"})
STT_FIX = "Fix: nothing in hc run or hc check transcribes yet (docs/sprints/F095.md section 7)"
STT_STREAM_FILE = "brain/hc/session/cloud_voice.py"  # ADR 0088: the app tree's cloud speech wiring
STT_STREAM_MODULE = "hc.audio.cloud"


def _hits(tree: ast.AST) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        bad = False
        if isinstance(node, ast.Import):
            bad = any(a.name == MODULE or a.name.startswith(MODULE + ".") for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            named = any(a.name == "probe" for a in node.names)
            bad = module == MODULE or (module == "hc.providers" and named)
        elif isinstance(node, ast.Name):
            bad = node.id == NAME
        elif isinstance(node, ast.Attribute):
            bad = node.attr == NAME
        elif isinstance(node, ast.Constant):
            bad = node.value in (NAME, MODULE)
        if bad:
            lines.append(getattr(node, "lineno", 0))
    return lines


def _stt_module(name: str) -> bool:
    return name == STT_MODULE or name.startswith(STT_MODULE + ".")


def _stt_hits(tree: ast.AST, stream_ok: bool = False) -> list[int]:
    """F095: any import of hc.audio, or the transcribe names, anywhere in session/ or cli/ (no exception)."""
    lines = []
    for node in ast.walk(tree):
        bad = False
        if isinstance(node, ast.Import):
            bad = any(_stt_module(a.name) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if stream_ok and module == STT_STREAM_MODULE and node.level == 0:
                bad = any(a.name in STT_NAMES for a in node.names)
                if bad:
                    lines.append(node.lineno)
                continue
            bad = _stt_module(module) or (module == "hc" and any(a.name == "audio" for a in node.names))
            bad = bad or any(a.name in STT_NAMES for a in node.names)
        elif isinstance(node, ast.Name):
            bad = node.id in STT_NAMES
        elif isinstance(node, ast.Attribute):
            bad = node.attr in STT_NAMES
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            bad = node.value in STT_NAMES or _stt_module(node.value)
        if bad:
            lines.append(getattr(node, "lineno", 0))
    return lines


def violations(root: Path) -> list[str]:
    out = []
    for package in PACKAGES:
        for path in sorted((root / package).rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
            for line in _stt_hits(tree, stream_ok=rel == STT_STREAM_FILE):
                out.append(f"{rel}:{line}: speech-to-text in hc run or hc check. {STT_FIX}")
            if rel in ALLOWED:
                continue
            for line in _hits(tree):
                out.append(f"{rel}:{line}: probing outside hc check. {FIX}")
    return out
