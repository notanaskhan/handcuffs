"""F159: the pre-ship bundle scan, on fake bundles in tmp_path."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

TOOL = Path(__file__).parents[3] / "tools/bundle_scan.py"


@pytest.fixture(scope="module")
def scan() -> ModuleType:
    spec = importlib.util.spec_from_file_location("bundle_scan", TOOL)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bundle(tmp_path: Path) -> Path:
    app = tmp_path / "handcuffs.app/Contents"
    site = app / "Resources/brain/python/lib/python3.14/site-packages"
    (site / "hc").mkdir(parents=True)
    (site / "hc/__init__.py").write_text("")
    (app / "MacOS").mkdir()
    (app / "MacOS/HCMenuBar").write_bytes(b"\xcf\xfa\xed\xfe")
    (app / "MacOS/hc-client").write_bytes(b"\xcf\xfa\xed\xfe")
    return tmp_path / "handcuffs.app"


def test_a_clean_bundle_passes(scan: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = bundle(tmp_path)
    assert scan.main([str(app), "--forbid", "/Users/builder/repo"]) == 0
    assert "clean" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("relative", "content", "kind"),
    [
        ("Contents/Resources/brain/python/lib/python3.14/test/x.py", "", "test file"),
        ("Contents/Resources/brain/python/lib/python3.14/site-packages/hc/test_x.py", "", "test file"),
        (
            "Contents/Resources/brain/python/lib/python3.14/site-packages/pytest/__init__.py",
            "",
            "dev dependency",
        ),
        ("Contents/MacOS/hc-stop-check", "", "check tool"),
        ("Contents/Resources/id.p12", "", "key or secret file"),
        ("Contents/Resources/other/cacert.pem", "", "key or secret file"),
        ("Contents/Resources/a.txt", "key sk-ant-api03-abcdefghijkl", "secret-looking string"),
        ("Contents/Resources/b.pyc", "/Users/builder/repo/brain/hc/x.py", "build-machine path"),
    ],
)
def test_forbidden_content_fails_without_printing_the_value(
    scan: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    relative: str,
    content: str,
    kind: str,
) -> None:
    app = bundle(tmp_path)
    target = app / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    assert scan.main([str(app), "--forbid", "/Users/builder/repo"]) == 1
    err = capsys.readouterr().err
    assert kind in err
    assert "abcdefghijkl" not in err
