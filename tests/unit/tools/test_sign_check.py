"""F106 `make sign-check` (app/Support/sign-check.sh, docs/sprints/F106.md § 1.3, T6): reports the signing
identity of every built bundle and judges the dev bundle against the configured mode. Read-only. Fakes
stand in for codesign and security; one case parses the real /usr/bin/codesign's ad hoc output (no
keychain)."""

import shutil
import subprocess
from pathlib import Path

import pytest

from unit.tools.signing_fakes import (
    ADHOC_FLAGS,
    CDHASH_DR,
    NAME,
    SHA1,
    SIGN_CHECK,
    STABLE_DR,
    Fakes,
    bundle,
    install,
    listing,
    run,
    tree_bytes,
)

ADHOC = "mode=adhoc\nnotarize=off\n"
OTHER = "0123456789ABCDEF0123456789ABCDEF01234567"


@pytest.fixture
def fakes(tmp_path: Path) -> Fakes:
    return install(tmp_path)


def check(fakes: Fakes, **kw: object) -> subprocess.CompletedProcess[str]:
    return run(SIGN_CHECK, fakes, [], **kw)  # type: ignore[arg-type]


def designated(out: str) -> list[str]:
    return [line.strip() for line in out.splitlines() if line.strip().startswith("designated:")]


def test_a_stable_self_signed_build_reports_its_identity_and_the_same_dr_after_a_rebuild(
    fakes: Fakes,
) -> None:
    bundle(fakes.build_root, mode=f"self-signed:{NAME}", exe=b"one")
    first = check(fakes)
    assert first.returncode == 0, first.stdout + first.stderr
    assert "handcuffs-dev.app" in first.stdout
    assert f"authority: {NAME}" in first.stdout and "runtime: yes" in first.stdout
    assert f"mode: self-signed:{NAME}" in first.stdout
    assert f"stable: self-signed {SHA1}" in first.stdout
    shutil.rmtree(fakes.build_root / "handcuffs-dev.app")
    bundle(fakes.build_root, mode=f"self-signed:{NAME}", exe=b"two, rebuilt")
    second = check(fakes)
    assert second.returncode == 0
    assert (
        designated(first.stdout)
        == designated(second.stdout)
        == ["designated: " + STABLE_DR.removeprefix("designated => ")]
    )


def test_an_adhoc_build_in_adhoc_mode_is_reported_as_resetting_but_passes(fakes: Fakes) -> None:
    fakes.set_codesign(dr=CDHASH_DR, flags=ADHOC_FLAGS, authority="-")
    bundle(fakes.build_root, mode="adhoc")
    result = check(fakes, conf=ADHOC)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "authority: ad hoc" in result.stdout and "resets on rebuild: ad hoc (cdhash)" in result.stdout
    assert not fakes.security_log.exists()


@pytest.mark.parametrize(
    ("conf", "codesign", "message"),
    [
        (None, {"dr": CDHASH_DR, "flags": ADHOC_FLAGS, "authority": "-"}, "resets on rebuild"),
        (ADHOC, {}, "configured adhoc"),
        (None, {"dr": STABLE_DR.replace(SHA1.lower(), OTHER.lower())}, "identity changed"),
        (None, {"flags": ADHOC_FLAGS.replace("adhoc,runtime", "none")}, "runtime: no"),
        (None, {"dr": STABLE_DR + ' or cdhash H"' + "1" * 40 + '"'}, "unexpected"),
    ],
)
def test_a_dev_bundle_that_does_not_match_the_mode_exits_1(
    fakes: Fakes, conf: str | None, codesign: dict[str, object], message: str
) -> None:
    fakes.set_codesign(**codesign)  # type: ignore[arg-type]
    bundle(fakes.build_root, mode="x")
    kw: dict[str, object] = {} if conf is None else {"conf": conf}
    result = check(fakes, **kw)
    assert result.returncode == 1, result.stdout + result.stderr
    assert message in result.stdout + result.stderr


def test_no_dev_bundle_exits_1(fakes: Fakes) -> None:
    bundle(fakes.build_root, name="FixtureApp.app")
    result = check(fakes)
    assert result.returncode == 1 and "handcuffs-dev.app is missing" in result.stdout + result.stderr


def test_a_missing_identity_exits_2(fakes: Fakes) -> None:
    bundle(fakes.build_root)
    fakes.set_identities(listing())
    result = check(fakes)
    assert result.returncode == 2 and "make sign-identity" in result.stderr


def test_a_bad_conf_exits_2_and_touches_no_bundle(fakes: Fakes) -> None:
    bundle(fakes.build_root)
    bundle(fakes.build_root / "handcuffs-dev.ab12CD")
    before = tree_bytes(fakes.build_root)
    result = check(fakes, conf="mode=adhoc\nidentity=x\n")
    assert result.returncode == 2 and "only mode= and notarize=" in result.stderr
    assert tree_bytes(fakes.build_root) == before


def test_staging_dirs_and_leftovers_are_skipped_and_other_bundles_do_not_count(fakes: Fakes) -> None:
    bundle(fakes.build_root)
    bundle(fakes.build_root / "handcuffs-dev.ab12CD")
    (fakes.build_root / "handcuffs-dev.app.previous.123").mkdir()
    bundle(fakes.build_root, name="FixtureApp.app", mode="")
    result = check(fakes)
    assert result.returncode == 0, result.stdout + result.stderr
    headers = [line for line in result.stdout.splitlines() if line.endswith(".app")]
    assert headers == ["FixtureApp.app", "handcuffs-dev.app"]
    assert "previous" not in result.stdout and "ab12CD" not in result.stdout


def test_sign_check_never_signs(fakes: Fakes) -> None:
    bundle(fakes.build_root)
    check(fakes)
    calls = fakes.codesign_log.read_text().splitlines()
    assert calls and all(c.startswith(("-d ", "-dv ", "-dvv ")) for c in calls), calls


def test_the_real_codesigns_adhoc_output_is_parsed(fakes: Fakes) -> None:
    """T6(k): the real /usr/bin/codesign ad hoc signs a throwaway bundle in tmp (no identity, no keychain);
    sign-check reads its real `# designated => cdhash …` output."""
    app = bundle(fakes.build_root, mode="adhoc")
    shutil.copy("/usr/bin/true", app / "Contents/MacOS/HCMenuBar")
    subprocess.run(
        ["/usr/bin/codesign", "--force", "--sign", "-", "--options", "runtime", "--timestamp=none", str(app)],
        check=True,
        capture_output=True,
        timeout=30,
    )
    result = check(fakes, conf=ADHOC, real_codesign=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "resets on rebuild: ad hoc (cdhash)" in result.stdout
    assert "authority: ad hoc" in result.stdout and "runtime: yes" in result.stdout
    assert any(line.startswith('designated: cdhash H"') for line in designated(result.stdout))
