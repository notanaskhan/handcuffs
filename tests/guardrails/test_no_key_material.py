"""F106 guardrail (docs/sprints/F106.md § 1.5, T12): no private key, certificate or key container is ever
tracked. The signing identity lives only in the human's login keychain."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[2]
DASHES = "-" * 5
PEM = re.compile(DASHES + r"BEGIN (?:[A-Z ]*PRIVATE KEY|CERTIFICATE|PKCS12)" + DASHES)
EXTENSIONS = (".p12", ".pfx", ".pem", ".cer", ".key", ".keychain", ".keychain-db")


def tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True, timeout=30
    ).stdout.decode()
    return [p for p in out.split("\0") if p]


def findings(names: list[str], read: dict[str, str] | None = None) -> list[str]:
    bad = [n for n in names if n.lower().endswith(EXTENSIONS)]
    for name in names:
        text = (read or {}).get(name)
        if text is None:
            path = ROOT / name
            if not path.is_file() or path.stat().st_size > 2_000_000:
                continue
            text = path.read_bytes().decode("utf-8", "ignore")
        if PEM.search(text):
            bad.append(name)
    return bad


def test_no_tracked_key_material() -> None:
    assert findings(tracked()) == []


def test_the_guardrail_flags_containers_and_pem_blocks() -> None:
    header = DASHES + "BEGIN " + "ENCRYPTED PRIVATE KEY" + DASHES
    cert = DASHES + "BEGIN " + "CERTIFICATE" + DASHES
    names = ["x.p12", "a/b.PEM", "ok.txt", "k.txt", "c.txt"]
    read = {"ok.txt": "nothing", "k.txt": header, "c.txt": cert, "x.p12": "", "a/b.PEM": ""}
    assert findings(names, read) == ["x.p12", "a/b.PEM", "k.txt", "c.txt"]


def test_gitignore_keeps_key_files_out() -> None:
    ignore = (ROOT / ".gitignore").read_text().splitlines()
    for ext in (".p12", ".pfx", ".pem", ".cer", ".key"):
        assert f"*{ext}" in ignore
