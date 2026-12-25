"""F003: the Swift client bundles a byte-for-byte copy of protocol/schema; any drift fails here."""

from pathlib import Path

ROOT = Path(__file__).parents[2]
SOURCE = ROOT / "protocol/schema"
COPY = ROOT / "app/Sources/HCProtocol/Schema"


def _files(root: Path) -> dict[str, bytes]:
    files = (p for p in sorted(root.rglob("*")) if p.is_file() and p.name != ".DS_Store")
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in files}


def test_swift_schema_copy_has_the_same_files() -> None:
    assert sorted(_files(COPY)) == sorted(_files(SOURCE))
    assert (
        len(_files(SOURCE)) == 43
    )  # F053 v1.5, F102 v1.7, F185 v1.9, F191 v1.12: two each; v1.15 six; v1.23 three; v1.24 two


def test_swift_schema_copy_is_byte_identical() -> None:
    source, copy = _files(SOURCE), _files(COPY)
    assert [name for name in source if copy.get(name) != source[name]] == []
