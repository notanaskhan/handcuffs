"""F106 isolation guards (docs/sprints/F106.md § 2.0, T10, T11): only signing_fakes runs the signing scripts;
no test runs a make target that signs or touches the keychain; every security/openssl call in the scripts
goes through the checked tool paths; make-menubar-app.sh clears test overrides and preflights before swift;
the Makefile targets; ADR 0057's required content."""

import re
from pathlib import Path

from unit.tools.signing_fakes import MAKE_IDENTITY, ROOT, SIGN, SIGN_CHECK, SUPPORT

SCRIPTS = [SIGN, SIGN_CHECK, MAKE_IDENTITY, SUPPORT / "signing-lib.sh"]
TESTS = ROOT / "tests"
ADR = ROOT / "docs/decisions/0057-stable-self-signed-identity.md"


def test_only_the_fakes_module_runs_the_signing_scripts() -> None:
    literal = re.compile(r"[\"'][^\"'\n]*(?:sign\.sh|sign-check\.sh|make-dev-identity\.sh)[\"']")
    offenders = [
        str(p.relative_to(ROOT))
        for p in TESTS.rglob("*.py")
        if p.name not in {"signing_fakes.py", Path(__file__).name} and literal.search(p.read_text())
    ]
    assert offenders == []


def test_no_test_runs_a_make_target_that_signs_or_touches_the_keychain() -> None:
    targets = r"(?:sign-identity|sign-check|app-dev)"
    argv = re.compile(rf"[\"']make[\"']\s*,\s*[\"']{targets}[\"']")
    shell = re.compile(rf"(?:subprocess|Popen|system|check_output|\brun\().*make {targets}")
    offenders = [
        f"{p.relative_to(ROOT)}:{n}"
        for p in TESTS.rglob("*.py")
        if p.name != Path(__file__).name
        for n, line in enumerate(p.read_text().splitlines(), 1)
        if argv.search(line) or shell.search(line)
    ]
    assert offenders == []


def test_scripts_call_security_and_openssl_only_through_the_checked_paths() -> None:
    for script in SCRIPTS:
        for n, line in enumerate(script.read_text().splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            code = re.sub(r"\"[^\"]*\"|'[^']*'", "", line)  # quoted text is data, not a call
            for tool in ("security", "openssl"):
                for _ in re.finditer(rf"(?<![\w$-]){tool}\b", code):
                    default = f"HC_{tool.upper()}_BIN=/usr/bin/{tool}"
                    allowed = script.name == "signing-lib.sh" and default in code
                    assert allowed, f"{script.name}:{n}: call {tool} through $HC_{tool.upper()}_BIN: {line}"


def test_no_script_traces_its_commands() -> None:
    for script in SCRIPTS:
        text = script.read_text()
        assert not re.search(r"set -[a-z]*x|bash -x", text), script.name


def test_scripts_force_the_c_locale() -> None:
    for script in SCRIPTS:
        assert "export LC_ALL=C" in script.read_text(), script.name


def test_make_menubar_app_clears_overrides_and_preflights_before_swift() -> None:
    lines = (SUPPORT / "make-menubar-app.sh").read_text().splitlines()
    first_swift = next(i for i, line in enumerate(lines) if line.startswith("swift "))
    unset = next(i for i, line in enumerate(lines) if line.startswith("unset "))
    preflight = next(i for i, line in enumerate(lines) if "sign.sh --preflight" in line)
    assert unset < preflight < first_swift
    for var in ("HC_SIGN_TEST_ROOT", "HC_CODESIGN", "HC_SECURITY", "HC_OPENSSL", "HC_SIGN_ENTITLEMENTS"):
        assert var in lines[unset]


def makefile_targets() -> dict[str, list[str]]:
    targets: dict[str, list[str]] = {}
    current = None
    for line in (ROOT / "Makefile").read_text().splitlines():
        m = re.match(r"^([\w-]+):(.*)$", line)
        if m:
            current = m.group(1)
            targets[current] = [m.group(2)]
        elif current and line.startswith("\t"):
            targets[current].append(line)
        elif not line.strip():
            current = None
    return targets


def test_makefile_sign_targets_call_exactly_their_scripts_with_overrides_cleared() -> None:
    t = makefile_targets()
    clear = "env -u HC_SIGN_TEST_ROOT -u HC_SECURITY -u HC_OPENSSL -u HC_CODESIGN -u HC_SIGN_ENTITLEMENTS"
    assert t["sign-identity"][1:] == [f"\t{clear} app/Support/make-dev-identity.sh"]
    assert t["sign-check"][1:] == [f"\t{clear} app/Support/sign-check.sh"]
    phony = (ROOT / "Makefile").read_text().split(".PHONY:", 1)[1].split("\n\n", 1)[0]
    assert "sign-identity" in phony and "sign-check" in phony


def test_no_test_lint_or_build_target_depends_on_the_identity() -> None:
    for name, body in makefile_targets().items():
        if name in {"sign-identity", "sign-check"}:
            continue
        assert "sign-identity" not in " ".join(body) and "make-dev-identity" not in " ".join(body), name
    assert "sign-identity" not in (ROOT / "init.sh").read_text()


def test_adr_0057_explains_the_reset_and_the_release_boundary() -> None:
    text = ADR.read_text()
    assert "TN3127" in text and "tn3127-inside-code-signing-requirements" in text
    assert re.search(r"ad hoc .{0,80}resets? .{0,40}(TCC|privacy grants)", text, re.S)
    assert "must never sign a release" in text
    assert "LibreSSL 3.3.6" in text and "macOS 27.2.1" in text
