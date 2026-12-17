"""Guardrail (F095 section 5, rev 2 item 6): audio never touches disk or a log on our side.

In the speech modules (SCOPE) no file, log, print, process or serialisation path may appear: banned imports
(BANNED_MODULES, in any form), banned names (BANNED_NAMES, as a name or `getattr` string), banned attributes
(BANNED_ATTRS, as `module.attr` text or a bare `.attr` for the method names), and the `files=` keyword in
any call (httpx's `files=` can read file objects; the body is built in memory by `multipart`). Known limits:
computed names and code reached through another module are not traced; review catches those.
"""

import ast
from pathlib import Path

SCOPE_FILES = ("brain/hc/providers/stt.py", "brain/hc/providers/stt_openai.py",
               "brain/hc/providers/stt_parse.py", "brain/hc/providers/multipart.py")  # fmt: skip
SCOPE_DIRS = ("brain/hc/audio",)
BANNED_MODULES = frozenset({"pickle", "marshal", "shelve", "mmap", "subprocess", "tempfile", "wave",
                            "logging",
                            "pathlib", "shutil", "io", "aifc", "sunau"})  # fmt: skip
BANNED_NAMES = frozenset({"open", "print", "Path", "getLogger", "breakpoint"})
BANNED_ATTRS = frozenset({"os.open", "os.write", "os.fdopen", "os.replace", "os.rename", "os.makedirs",
                          "os.mkfifo", "os.mkdir", "os.system", "os.popen", "sys.stdout",
                          "sys.stderr"})  # fmt: skip
BANNED_METHODS = frozenset({"write_bytes", "write_text", "getLogger", "open"})
FIX = "Fix: audio and transcripts stay in memory (docs/sprints/F095.md section 5); no file, log or print here"


def scoped(root: Path) -> list[Path]:
    files = [root / rel for rel in SCOPE_FILES if (root / rel).exists()]
    for folder in SCOPE_DIRS:
        files += sorted((root / folder).rglob("*.py"))
    return files


def _module_hit(name: str) -> bool:
    return name.split(".", 1)[0] in BANNED_MODULES


def _hits(tree: ast.AST) -> list[tuple[int, str]]:
    out = []
    for node in ast.walk(tree):
        what = None
        imported = [a.name for a in node.names] if isinstance(node, ast.Import) else []
        if isinstance(node, ast.ImportFrom) and node.module:
            imported = [node.module]
        if any(_module_hit(name) for name in imported):
            what = "import"
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            what = node.id
        elif isinstance(node, ast.Attribute) and (ast.unparse(node) in BANNED_ATTRS
                                                   or node.attr in BANNED_METHODS):  # fmt: skip
            what = ast.unparse(node)
        elif isinstance(node, ast.Constant) and node.value in BANNED_NAMES | BANNED_METHODS:
            what = str(node.value)
        elif isinstance(node, ast.Call) and any(k.arg == "files" for k in node.keywords):
            what = "files="
        if what is not None:
            out.append((getattr(node, "lineno", 0), what))
    return out


def violations(root: Path) -> list[str]:
    out = []
    for path in scoped(root):
        rel = path.relative_to(root).as_posix()
        for line, what in _hits(ast.parse(path.read_text(encoding="utf-8"), filename=rel)):
            out.append(f"{rel}:{line}: {what} in a speech module. {FIX}")
    return out
