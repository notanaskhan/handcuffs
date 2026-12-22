"""F159: scans a built handcuffs.app before it ships (run by app/Support/make-release-app.sh).

Fails (exit 1, one line per finding, never a matched secret value) on: tests or test tooling, dev dependencies,
check tools (hc-* other than hc-client), key or certificate files, secret-looking strings, and any of the given
build-machine paths (the repo, $HOME) inside any file. Prints the bundle size on success.
Usage: python tools/bundle_scan.py <X.app> [--forbid <path>]...
"""

import argparse
import re
import sys
from collections.abc import Iterable
from pathlib import Path

TEST_DIRS = {"test", "tests", "idle_test", "testing", "conftest.py"}
DEV_PACKAGES = {
    "pytest",
    "_pytest",
    "pytest_asyncio",
    "xdist",
    "mypy",
    "ruff",
    "jsonschema",
    "pip",
    "hatchling",
}
KEY_SUFFIXES = {".p12", ".pfx", ".pem", ".cer", ".key", ".env"}
SECRET = re.compile(rb"sk-ant-[A-Za-z0-9_-]{8,}|sk-[A-Za-z0-9]{32,}|-----BEGIN [A-Z ]*PRIVATE KEY-----")
ALLOWED_TOOL = "hc-client"
CA_BUNDLE = ("certifi", "cacert.pem")  # public CA certificates httpx needs, not a key


def findings(bundle: Path, forbid: Iterable[str]) -> list[str]:
    needles = [p.encode() for p in forbid if p and p != "/"]
    out: list[str] = []
    for path in sorted(bundle.rglob("*")):
        rel = path.relative_to(bundle)
        name = path.name
        if name in TEST_DIRS or name.startswith("test_") and name.endswith(".py"):
            out.append(f"test file: {rel}")
        elif path.is_dir() and path.parent.name == "site-packages" and name in DEV_PACKAGES:
            out.append(f"dev dependency: {rel}")
        elif name.startswith("hc-") and name != ALLOWED_TOOL:
            out.append(f"check tool: {rel}")
        elif path.suffix in KEY_SUFFIXES and (path.parent.name, name) != CA_BUNDLE:
            out.append(f"key or secret file: {rel}")
        if not path.is_file() or path.is_symlink():
            continue
        data = path.read_bytes()
        if SECRET.search(data):
            out.append(f"secret-looking string: {rel}")
        out.extend(f"build-machine path in: {rel}" for needle in needles if needle in data)
    return out


def size(bundle: Path) -> int:
    return sum(p.stat().st_size for p in bundle.rglob("*") if p.is_file() and not p.is_symlink())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bundle_scan")
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--forbid", action="append", default=[])
    args = parser.parse_args(argv)
    found = findings(args.bundle, args.forbid)
    for line in found:
        print(f"bundle_scan: {line}", file=sys.stderr)
    if found:
        return 1
    print(f"bundle_scan: clean, {size(args.bundle) / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
