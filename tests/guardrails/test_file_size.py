"""F007: no source file over 400 lines (CLAUDE.md: keep files small, split past ~400)."""

from pathlib import Path

ROOT = Path(__file__).parents[2]
LIMIT = 400
ROOTS = ["brain", "tests", "app/Sources", "app/Tests", "bench", "tools/live", "init.sh"]
SUFFIXES = {".py", ".swift", ".sh"}
EXCLUDED = {"fixtures", "spikes", ".venv", "__pycache__", ".build"}


def _sources(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    if not root.is_dir():
        return []
    return [
        p
        for p in root.rglob("*")
        if p.is_file()
        and (p.suffix in SUFFIXES or p.name == "Makefile")
        and not EXCLUDED & set(p.relative_to(root).parts)
    ]


def oversized(base: Path, roots: list[str] = ROOTS) -> list[str]:
    problems = []
    for root in roots:
        for path in sorted(_sources(base / root)):
            lines = len(path.read_text(encoding="utf-8").splitlines())
            if lines > LIMIT:
                rel = path.relative_to(base)
                problems.append(
                    f"{rel} has {lines} lines (limit {LIMIT}): split it into smaller single-purpose modules"
                )
    return problems


def test_no_source_file_over_limit() -> None:
    problems = oversized(ROOT)
    assert not problems, "\n".join(problems)


def _write(path: Path, lines: int, trailing_newline: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join("x = 1" for _ in range(lines))
    path.write_text(text + ("\n" if trailing_newline else ""))


def test_oversized_files_are_reported_with_fix_it(tmp_path: Path) -> None:
    _write(tmp_path / "brain/x.py", 401)
    _write(tmp_path / "brain/hc/a/b.py", 401)
    _write(tmp_path / "app/Sources/X/Y.swift", 401)
    _write(tmp_path / "brain/no_newline.py", 401, trailing_newline=False)
    _write(tmp_path / "brain/ok.py", 400)
    _write(tmp_path / "brain/fixtures/big.py", 401)
    problems = oversized(tmp_path)
    assert sorted(p.split(" ")[0] for p in problems) == [
        "app/Sources/X/Y.swift", "brain/hc/a/b.py", "brain/no_newline.py", "brain/x.py",
    ]  # fmt: skip
    assert all("has 401 lines" in p and "split it" in p for p in problems)


def test_removing_the_file_clears_it_and_missing_roots_are_fine(tmp_path: Path) -> None:
    _write(tmp_path / "brain/x.py", 401)
    assert oversized(tmp_path)
    (tmp_path / "brain/x.py").unlink()
    assert oversized(tmp_path) == []
