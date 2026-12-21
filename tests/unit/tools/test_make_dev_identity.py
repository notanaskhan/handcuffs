"""F106 `make sign-identity` (app/Support/make-dev-identity.sh, docs/sprints/F106.md § 1.4, T7/T8). Only a
human runs the real thing, once. Here a fake `security` stands in for the keychain (its `import` copies the
p12 into tmp_path only) and a logging wrapper runs the real /usr/bin/openssl, offline, inside tmp_path."""

import re
import signal
import subprocess
import time
from pathlib import Path

import pytest

from unit.tools.signing_fakes import (
    MAKE_IDENTITY,
    NAME,
    ONE,
    SHA1,
    Fakes,
    install,
    listing,
    openssl_wrapper,
    run,
)

OTHER = "0123456789ABCDEF0123456789ABCDEF01234567"


@pytest.fixture
def fakes(tmp_path: Path) -> Fakes:
    f = install(tmp_path)
    f.set_identities(listing())
    (tmp_path / "identities.after").write_text(ONE)
    return f


def create(fakes: Fakes, answer: str = NAME, env: dict[str, str] | None = None, **kw: object):  # type: ignore[no-untyped-def]
    full = {"HC_OPENSSL": str(openssl_wrapper(fakes.tmp)), **(env or {})}
    return run(MAKE_IDENTITY, fakes, [], env=full, stdin=answer + "\n", **kw)  # type: ignore[arg-type]


def openssl(*args: str) -> str:
    return subprocess.run(
        ["/usr/bin/openssl", *args], capture_output=True, text=True, timeout=30, check=True
    ).stdout


def import_argv(fakes: Fakes) -> list[str]:
    return [line for line in fakes.security_log.read_text().splitlines() if line.startswith("import ")]


def passphrase(fakes: Fakes) -> str:
    (line,) = import_argv(fakes)
    return line.split(" -P ", 1)[1]


def test_creates_one_code_signing_identity_through_the_fake_keychain(fakes: Fakes) -> None:
    result = create(fakes)
    assert result.returncode == 0, result.stdout + result.stderr
    (line,) = import_argv(fakes)
    keychain = f"{fakes.home}/Library/Keychains/login.keychain-db"
    assert re.fullmatch(
        rf"import \S+/id\.p12 -k {re.escape(keychain)} -f pkcs12 -x -T /usr/bin/codesign -P \S+", line
    ), line
    assert " -A" not in line
    assert not any("add-trusted-cert" in c for c in fakes.security_log.read_text().splitlines())
    pw = passphrase(fakes)
    cert = openssl("pkcs12", "-in", str(fakes.tmp / "seen/id.p12"), "-nokeys", "-passin", f"pass:{pw}")
    text = subprocess.run(
        ["/usr/bin/openssl", "x509", "-noout", "-text"],
        input=cert,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout
    assert f"Subject: CN={NAME}" in text.replace(" = ", "=") and f"Issuer: CN={NAME}" in text.replace(
        " = ", "="
    )
    assert "Code Signing" in text and "CA:FALSE" in text and "3072 bit" in text
    assert "sha256WithRSAEncryption" in text and "Digital Signature" in text
    dates = subprocess.run(
        ["/usr/bin/openssl", "x509", "-noout", "-startdate", "-enddate"],
        input=cert, capture_output=True, text=True, timeout=30,
    ).stdout  # fmt: skip
    years = [int(y) for y in re.findall(r" (\d{4}) GMT", dates)]
    assert len(years) == 2 and 9 <= years[1] - years[0] <= 10
    assert "ENCRYPTED" in (fakes.tmp / "seen/key.pem").read_text()  # never written unencrypted
    openssl_log = (fakes.tmp / "openssl.log").read_text()
    assert "-nodes" not in openssl_log and pw not in openssl_log and "-legacy" not in openssl_log
    security_env = (fakes.tmp / "security.env").read_text()
    assert "HC_ID_PASS" not in security_env
    out = result.stdout + result.stderr
    assert pw not in out and "-----BEGIN" not in out
    assert SHA1 in result.stdout
    mode, parent = (fakes.tmp / "seen/dir.txt").read_text().split(" ", 1)
    assert mode == "700" and Path(parent.strip()).resolve().parent == fakes.tmpdir.resolve()
    assert list(fakes.tmpdir.iterdir()) == []


def test_the_password_steps_come_before_the_confirmation_prompt(fakes: Fakes) -> None:
    result = create(fakes)
    out = result.stdout
    assert out.index("Always Allow") < out.index("Type the identity name")
    assert "login keychain" in out


def test_a_failed_import_leaves_nothing_behind(fakes: Fakes) -> None:
    result = create(fakes, env={"HC_FAKE_IMPORT_CODE": "1"})
    assert result.returncode == 2
    assert list(fakes.tmpdir.iterdir()) == []


@pytest.mark.timing  # polls a wall-clock deadline while the fake import sleeps
def test_sigterm_during_import_leaves_nothing_behind(fakes: Fakes) -> None:
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(fakes.home),
        "TMPDIR": str(fakes.tmpdir),
        "HC_SIGNING_CONF": str(fakes.tmp / "signing.conf"),
        "HC_SIGN_TEST_ROOT": str(fakes.build_root),
        "HC_SECURITY": str(fakes.security),
        "HC_OPENSSL": str(openssl_wrapper(fakes.tmp)),
        "HC_FAKE_IMPORT_SLEEP": "2",
    }
    (fakes.tmp / "signing.conf").write_text(f"mode=self-signed:{NAME}\n")
    proc = subprocess.Popen(
        ["/bin/bash", str(MAKE_IDENTITY)], env=env, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )  # fmt: skip
    assert proc.stdin is not None
    proc.stdin.write(NAME + "\n")
    proc.stdin.close()
    deadline = time.monotonic() + 30
    while not (fakes.tmp / "seen/dir.txt").exists():
        assert time.monotonic() < deadline and proc.poll() is None
        time.sleep(0.02)
    proc.send_signal(signal.SIGTERM)
    proc.wait(timeout=30)
    assert proc.returncode != 0
    assert list(fakes.tmpdir.iterdir()) == []


def test_a_tmpdir_under_documents_is_refused(fakes: Fakes) -> None:
    docs = fakes.home / "Documents"
    docs.mkdir()
    result = create(fakes, env={"TMPDIR": str(docs)})
    assert result.returncode == 2 and "TMPDIR" in result.stderr
    assert import_argv(fakes) == [] and list(docs.iterdir()) == []


def test_an_existing_identity_is_kept(fakes: Fakes) -> None:
    fakes.set_identities(ONE)
    result = create(fakes)
    assert result.returncode == 0
    assert f"already present: {SHA1}; nothing to do" in result.stdout
    assert "If you did not create this certificate" in result.stdout
    assert import_argv(fakes) == [] and not (fakes.tmp / "openssl.log").exists()


def test_two_identities_are_refused_without_import(fakes: Fakes) -> None:
    fakes.set_identities(listing((SHA1, NAME, ""), (OTHER, NAME, "")))
    result = create(fakes)
    assert result.returncode == 2 and "keep one" in result.stderr and import_argv(fakes) == []


@pytest.mark.parametrize(
    ("conf", "env"),
    [("mode=adhoc\n", {}), (f"mode=self-signed:{NAME}\n", {"HC_SIGNING_MODE": "adhoc"})],
)
def test_adhoc_mode_is_refused(fakes: Fakes, conf: str, env: dict[str, str]) -> None:
    result = create(fakes, env=env, conf=conf)
    assert result.returncode == 2 and "self-signed" in result.stderr
    assert not fakes.security_log.exists()


@pytest.mark.parametrize("answer", ["", "handcuffs", "Handcuffs Dev", "yes"])
def test_a_wrong_confirmation_writes_nothing(fakes: Fakes, answer: str) -> None:
    result = create(fakes, answer=answer)
    assert result.returncode == 2 and "nothing was changed" in result.stderr
    calls = fakes.security_log.read_text().splitlines()
    assert calls and all(c.startswith("find-identity ") for c in calls)
    assert not (fakes.tmp / "openssl.log").exists()


def test_static_the_write_path_needs_a_terminal_outside_tests() -> None:
    text = MAKE_IDENTITY.read_text()
    assert re.search(r'\[ -z "\$\{HC_SIGN_TEST_ROOT:-\}" \] && \[ ! -t 0 \]', text)
    assert text.index("[ ! -t 0 ]") < text.index('"$HC_SECURITY_BIN" import')
    assert "trap" in text and "INT" in text and "TERM" in text and "HUP" in text
    assert "/usr/bin/openssl" in (MAKE_IDENTITY.parent / "signing-lib.sh").read_text()
