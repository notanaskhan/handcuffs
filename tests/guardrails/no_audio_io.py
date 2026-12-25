"""Guardrail (F095 section 5, rev 2 item 6): audio never touches disk or a log on our side.

In the speech modules (SCOPE) no file, log, print, process or serialisation path may appear: banned imports
(BANNED_MODULES, in any form), banned names (BANNED_NAMES, as a name or `getattr` string), banned attributes
(BANNED_ATTRS, as `module.attr` text or a bare `.attr` for the method names), and the `files=` keyword in
any call (httpx's `files=` can read file objects; the body is built in memory by `multipart`). Security
review LOW 2: module aliases (`import os as _o`) are resolved, `from os import write` (or any banned
`module.name`) is a hit, and `getattr(<module>, "<banned>")` too. Security re-check: `importlib`, `builtins`
and `sys` are banned imports here (no speech module needs them, so `sys.modules` is out too), and `__dict__`,
`__getattribute__`, `attrgetter` and `methodcaller` are flagged as names, attributes or strings.

Known limits: these checks are tripwires, not a sandbox. Computed names and code reached through another
module are not traced; review catches those. The real boundary for audio leaving this process is
`Router.stt()`'s sealed `SpeechRoute` plus `transcribe_utterance`'s checks; for disk and logs, it is that the
speech modules hold audio only in memory, which review and these tripwires keep honest.
"""

import ast
from pathlib import Path

SCOPE_FILES = ("brain/hc/providers/stt.py", "brain/hc/providers/stt_openai.py",
               "brain/hc/providers/stt_parse.py", "brain/hc/providers/multipart.py",
               "brain/hc/providers/stt_stream.py", "brain/hc/providers/stt_flux.py")  # fmt: skip
SCOPE_DIRS = ("brain/hc/audio",)
BANNED_MODULES = frozenset({"pickle", "marshal", "shelve", "mmap", "subprocess", "tempfile", "wave",
                            "logging",
                            "pathlib", "shutil", "io", "aifc", "sunau", "importlib",
                            "builtins", "sys"})  # fmt: skip
BANNED_NAMES = frozenset({"open", "print", "Path", "getLogger", "breakpoint", "__import__", "attrgetter",
                          "methodcaller"})  # fmt: skip
BANNED_ATTRS = frozenset({"os.open", "os.write", "os.fdopen", "os.replace", "os.rename", "os.makedirs",
                          "os.mkfifo", "os.mkdir", "os.system", "os.popen", "os.pwrite", "os.pwritev",
                          "os.writev", "os.sendfile", "sys.stdout", "sys.stderr"})  # fmt: skip
BANNED_METHODS = frozenset({"write_bytes", "write_text", "getLogger", "open", "__dict__", "__getattribute__",
                            "attrgetter", "methodcaller"})  # fmt: skip
FIX = "Fix: audio and transcripts stay in memory (docs/sprints/F095.md section 5); no file, log or print here"


def scoped(root: Path) -> list[Path]:
    files = [root / rel for rel in SCOPE_FILES if (root / rel).exists()]
    for folder in SCOPE_DIRS:
        files += sorted((root / folder).rglob("*.py"))
    return files


def _module_hit(name: str) -> bool:
    return name.split(".", 1)[0] in BANNED_MODULES


def _aliases(tree: ast.AST) -> dict[str, str]:
    """`import os as _o` -> {"_o": "os"}; `import os.path as p` -> {"p": "os.path"}."""
    return {a.asname: a.name for node in ast.walk(tree) if isinstance(node, ast.Import)
            for a in node.names if a.asname}  # fmt: skip


def _dotted(node: ast.expr, aliases: dict[str, str]) -> str:
    """The attribute chain as text, with a leading module alias replaced by the module's name."""
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        return _dotted(node.value, aliases) + "." + node.attr
    return ast.unparse(node)


def _from_hit(node: ast.ImportFrom) -> bool:
    module = node.module or ""
    return _module_hit(module) or any(f"{module}.{a.name}" in BANNED_ATTRS or a.name in BANNED_NAMES
                                      for a in node.names)  # fmt: skip


def _import_hit(node: ast.AST) -> bool:
    if isinstance(node, ast.Import):
        return any(_module_hit(a.name) for a in node.names)
    return isinstance(node, ast.ImportFrom) and _from_hit(node)


def _getattr_hit(node: ast.Call, aliases: dict[str, str]) -> bool:
    if not (isinstance(node.func, ast.Name) and node.func.id == "getattr" and len(node.args) >= 2):
        return False
    name = node.args[1]
    return isinstance(name, ast.Constant) and f"{_dotted(node.args[0], aliases)}.{name.value}" in BANNED_ATTRS


def _hits(tree: ast.AST) -> list[tuple[int, str]]:
    out = []
    aliases = _aliases(tree)
    for node in ast.walk(tree):
        what = None
        if _import_hit(node):
            what = "import"
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            what = node.id
        elif isinstance(node, ast.Attribute) and (_dotted(node, aliases) in BANNED_ATTRS
                                                   or node.attr in BANNED_METHODS):  # fmt: skip
            what = _dotted(node, aliases)
        elif isinstance(node, ast.Call) and _getattr_hit(node, aliases):
            what = "getattr"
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
