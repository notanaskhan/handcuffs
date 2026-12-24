"""F159: sign.sh signs the bundle's nested code first (dry run, fake tools): the bundled interpreter and its
modules plainly, hc-client with the stable identifier <prefix>.client and the hardened runtime."""

from pathlib import Path

import pytest

from unit.tools.signing_fakes import CLIENT_ENTITLEMENTS, SHA1, SIGN, Fakes, bundle, install, run

MACHO = b"\xcf\xfa\xed\xfe" + b"\0" * 12


@pytest.fixture
def fakes(tmp_path: Path) -> Fakes:
    return install(tmp_path)


def staged_with_brain(fakes: Fakes) -> Path:
    app = bundle(fakes.build_root / "handcuffs-release.AAAAAA", name="handcuffs.app")
    (app / "Contents/MacOS/hc-client").write_bytes(MACHO)
    (app / "Contents/MacOS/hc-client").chmod(0o755)
    bin_dir = app / "Contents/Resources/brain/python/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "python3.14").write_bytes(MACHO)
    (bin_dir / "python3.14").chmod(0o755)
    dynload = app / "Contents/Resources/brain/python/lib/python3.14/lib-dynload"
    dynload.mkdir(parents=True)
    (dynload / "_json.cpython-314-darwin.so").write_bytes(MACHO)
    (dynload / "notes.so").write_bytes(b"not a mach-o")  # skipped: wrong magic
    return app


def nested_lines(fakes: Fakes, app: Path, env: dict[str, str]) -> list[str]:
    result = run(
        SIGN, fakes, [str(app), str(fakes.tmp / "final.app")], env={"HC_SIGNING_DRY_RUN": "1", **env}
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    first_sign = next(i for i, line in enumerate(lines) if line.startswith("sign "))
    assert all(i < first_sign for i, line in enumerate(lines) if line.startswith("nested "))
    return [line for line in lines if line.startswith("nested ")]


def test_self_signed_nested_code_uses_the_identity_and_a_stable_client_identifier(fakes: Fakes) -> None:
    app = staged_with_brain(fakes)
    lines = nested_lines(fakes, app, {})
    assert len(lines) == 3
    client = next(line for line in lines if line.endswith("/MacOS/hc-client"))
    assert f"--sign {SHA1} " in client
    # ADR 0085: hc-client carries its own entitlements (calendars, address book); nothing else nested does
    assert (f"--identifier dev.handcuffs.client --options runtime --entitlements {CLIENT_ENTITLEMENTS} "
            "--timestamp=none") in client  # fmt: skip
    for line in lines:
        if line is not client:
            assert "--entitlements" not in line
            assert "--identifier" not in line and "--options" not in line


def test_adhoc_nested_code_is_ad_hoc_signed_too(fakes: Fakes) -> None:
    app = staged_with_brain(fakes)
    lines = nested_lines(fakes, app, {"HC_SIGNING_MODE": "adhoc"})
    assert len(lines) == 3 and all(" --sign - " in line for line in lines)


def test_a_plain_dev_bundle_has_no_nested_step(fakes: Fakes) -> None:
    app = bundle(fakes.build_root / "handcuffs-dev.AAAAAA")
    assert nested_lines(fakes, app, {}) == []
