"""F101 app/Support/sign.sh (§ 3.5, Rev 2 R7): mode precedence, refusals, the exact codesign argv, the mode
recorded before signing, and a failed sign or verify leaving no bundle at the final path and the previous one
untouched (M28). Offline: codesign is a fake script named by HC_CODESIGN; nothing real is signed."""

import os
import plistlib
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
SIGN = ROOT / "app/Support/sign.sh"
ENTITLEMENTS = ROOT / "app/Support/HCMenuBar.entitlements"
# fix-mic-entitlement: the hardened runtime (--options runtime) refuses the microphone prompt without this one
# resource-access entitlement (tccd: "Policy disallows prompt"). Nothing broader is ever signed in.
AUDIO_INPUT = {"com.apple.security.device.audio-input": True}
SIGN_ARGV = f"--force --sign - --options runtime --entitlements {ENTITLEMENTS} --timestamp=none"


def staged(tmp_path: Path) -> Path:
    app = tmp_path / "staging/handcuffs-dev.app"
    (app / "Contents").mkdir(parents=True)
    (app / "Contents/Info.plist").write_bytes(
        plistlib.dumps({"HCSigningMode": "", "CFBundleIdentifier": "x"})
    )
    return app


def fake_codesign(tmp_path: Path, sign_code: int = 0, verify_code: int = 0) -> Path:
    log = tmp_path / "codesign.log"
    path = tmp_path / "codesign"
    path.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$*" >> "{log}"\n'
        f'for a in "$@"; do [ "$a" = "--verify" ] && exit {verify_code}; done\n'
        # the mode must already be in the plist when signing starts (M28)
        f'last="$(eval echo \\${{$#}})"\n'
        f'/usr/bin/plutil -extract HCSigningMode raw "$last/Contents/Info.plist" >> "{log}"\n'
        f"exit {sign_code}\n"
    )
    path.chmod(0o755)
    return path


def run(
    tmp_path: Path,
    env: dict[str, str],
    conf: str | None = "mode=adhoc\nnotarize=off\n",
    final: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    conf_path = tmp_path / "signing.conf"
    if conf is not None:
        conf_path.write_text(conf)
    full = {"PATH": "/usr/bin:/bin", "HC_SIGNING_CONF": str(conf_path), **env}
    if "HC_CODESIGN" in env and "HC_SIGNING_DRY_RUN" not in env and "no_test_root" not in env:
        full.setdefault("HC_SIGN_TEST_ROOT", str(tmp_path / "staging"))  # the tests' build root
    full.pop("no_test_root", None)
    app = tmp_path / "staging/handcuffs-dev.app"
    return subprocess.run(
        ["/bin/bash", str(SIGN), str(app), str(final or tmp_path / "final.app")],
        env=full,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_dry_run_prints_every_step_in_order_and_changes_nothing(tmp_path: Path) -> None:
    app = staged(tmp_path)
    result = run(tmp_path, {"HC_SIGNING_DRY_RUN": "1", "HC_CODESIGN": "/usr/bin/codesign"})
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0] == "signing: adhoc (from signing.conf)"
    assert [line.split(" ")[0] for line in lines[1:]] == ["plist", "sign", "verify", "move"]
    assert lines[2] == f"sign /usr/bin/codesign {SIGN_ARGV} {app}"
    assert lines[3] == f"verify /usr/bin/codesign --verify --strict {app}"
    assert plistlib.loads((app / "Contents/Info.plist").read_bytes())["HCSigningMode"] == ""


@pytest.mark.parametrize(
    ("env", "conf", "expected"),
    [
        ({}, None, "adhoc (from default)"),
        ({}, "mode=self-signed:handcuffs dev\n", "self-signed:handcuffs dev (from signing.conf)"),
        ({"HC_SIGNING_MODE": "adhoc"}, "mode=self-signed:x\n", "adhoc (from environment)"),
        (
            {"HC_SIGNING_MODE": "self-signed:Env Name"},
            "mode=adhoc\n",
            "self-signed:Env Name (from environment)",
        ),
    ],
)
def test_precedence_env_then_conf_then_default(
    tmp_path: Path, env: dict[str, str], conf: str | None, expected: str
) -> None:
    staged(tmp_path)
    result = run(tmp_path, {"HC_SIGNING_DRY_RUN": "1", **env}, conf=conf)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[0] == f"signing: {expected}"


def test_a_self_signed_identity_is_one_argv_element(tmp_path: Path) -> None:
    staged(tmp_path)
    result = run(
        tmp_path, {"HC_SIGNING_DRY_RUN": "1", "HC_SIGNING_MODE": "self-signed:handcuffs dev; rm -rf /"}
    )
    assert result.returncode == 0
    assert "--sign handcuffs\\ dev\\;\\ rm\\ -rf\\ / " in result.stdout


@pytest.mark.parametrize(
    ("env", "conf", "message"),
    [
        ({"HC_SIGNING_MODE": "developer-id"}, None, "arrives with F158"),
        ({}, "mode=adhoc\nnotarize=on\n", "arrives with F158"),
        ({"HC_SIGNING_MODE": "self-signed:-v"}, None, "may not start with '-'"),
        ({"HC_SIGNING_MODE": "self-signed:--deep"}, None, "may not start with '-'"),
        ({"HC_SIGNING_MODE": "self-signed:"}, None, "needs an identity name"),
        ({"HC_SIGNING_MODE": "self-signed:a\nb"}, None, "is one line"),
        ({"HC_SIGNING_MODE": "something"}, None, "unknown signing mode"),
        ({}, "mode=adhoc\nidentity=x\n", "only mode= and notarize="),
    ],
)
def test_refusals_exit_2_and_delete_the_staged_bundle(
    tmp_path: Path, env: dict[str, str], conf: str | None, message: str
) -> None:
    app = staged(tmp_path)
    result = run(tmp_path, {"HC_CODESIGN": str(fake_codesign(tmp_path)), **env}, conf=conf)
    assert result.returncode == 2 and message in result.stderr
    assert not app.exists() and not (tmp_path / "final.app").exists()


def test_a_real_run_records_the_mode_before_signing_then_moves(tmp_path: Path) -> None:
    app = staged(tmp_path)
    codesign = fake_codesign(tmp_path)
    result = run(tmp_path, {"HC_CODESIGN": str(codesign)})
    assert result.returncode == 0, result.stderr
    final = tmp_path / "final.app"
    assert (
        not app.exists()
        and plistlib.loads((final / "Contents/Info.plist").read_bytes())["HCSigningMode"] == "adhoc"
    )
    log = (tmp_path / "codesign.log").read_text().splitlines()
    assert log[0] == f"{SIGN_ARGV} {app}"
    assert log[1] == "adhoc"  # the plist already said adhoc when codesign ran
    assert log[2] == f"--verify --strict {app}"


@pytest.mark.parametrize(("sign_code", "verify_code"), [(1, 0), (0, 1)])
def test_a_failed_sign_or_verify_leaves_the_previous_bundle_untouched(
    tmp_path: Path, sign_code: int, verify_code: int
) -> None:
    final = tmp_path / "final.app"
    (final / "Contents").mkdir(parents=True)
    (final / "Contents/marker").write_text("previous")
    app = staged(tmp_path)
    result = run(tmp_path, {"HC_CODESIGN": str(fake_codesign(tmp_path, sign_code, verify_code))}, final=final)
    assert result.returncode == 2
    assert not app.exists() and not (tmp_path / "staging/handcuffs-dev.app").exists()
    assert (final / "Contents/marker").read_text() == "previous"
    assert sorted(os.listdir(final / "Contents")) == ["marker"]


def test_the_committed_conf_is_adhoc_and_holds_no_secret() -> None:
    text = (ROOT / "app/Support/signing.conf").read_text()
    keys = [line.split("=", 1)[0] for line in text.splitlines() if line and not line.startswith("#")]
    assert keys == ["mode", "notarize"] and "mode=adhoc" in text and "notarize=off" in text


def test_the_bundle_plist_is_an_accessory_app_with_the_placeholder_id() -> None:
    info = plistlib.loads((ROOT / "app/Support/HCMenuBar-Info.plist").read_bytes())
    assert info["LSUIElement"] is True and info["CFBundleIdentifier"] == "dev.handcuffs.app"
    assert info["CFBundleExecutable"] == "HCMenuBar" and info["LSMinimumSystemVersion"] == "26.0"
    assert set(info) == {
        "CFBundleIdentifier",
        "CFBundleName",
        "CFBundleDisplayName",
        "CFBundleExecutable",
        "CFBundlePackageType",
        "CFBundleShortVersionString",
        "CFBundleVersion",
        "CFBundleInfoDictionaryVersion",
        "LSMinimumSystemVersion",
        "LSUIElement",
        "NSPrincipalClass",
        "NSHighResolutionCapable",
        "HCBrainExecutable",
        "HCSigningMode",
        "NSMicrophoneUsageDescription",  # F102: the push-to-talk permission prompt's text
    }
    assert info["NSMicrophoneUsageDescription"].startswith("handcuffs listens only while you hold")
    assert info["HCBrainExecutable"] == "" and info["HCSigningMode"] == ""  # filled by the scripts only


def test_outside_tests_and_dry_runs_hc_codesign_is_ignored_and_nothing_outside_app_build_is_deleted(
    tmp_path: Path,
) -> None:
    """Security review LOW: a real run uses /usr/bin/codesign whatever HC_CODESIGN says: never the fake;
    the real one ad-hoc signs this throwaway temp bundle, offline). A refusal outside a test root never
    deletes a staged bundle that isn't under app/.build."""
    staged(tmp_path)
    codesign = fake_codesign(tmp_path)
    result = run(tmp_path, {"HC_CODESIGN": str(codesign), "no_test_root": "1"})
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "codesign.log").exists()
    app = staged(tmp_path)
    refused = run(
        tmp_path, {"HC_CODESIGN": str(codesign), "HC_SIGNING_MODE": "developer-id", "no_test_root": "1"}
    )
    assert refused.returncode == 2 and app.exists()


def test_a_refusal_never_deletes_outside_the_build_root(tmp_path: Path) -> None:
    app = staged(tmp_path)
    other = tmp_path / "elsewhere"
    other.mkdir()
    env = {"HC_CODESIGN": str(fake_codesign(tmp_path)), "HC_SIGNING_MODE": "developer-id"}
    result = run(tmp_path, {**env, "HC_SIGN_TEST_ROOT": str(other)})
    assert result.returncode == 2 and app.exists()


def test_a_successful_swap_replaces_the_previous_bundle_and_leaves_nothing_aside(tmp_path: Path) -> None:
    final = tmp_path / "final.app"
    (final / "Contents").mkdir(parents=True)
    (final / "Contents/marker").write_text("previous")
    staged(tmp_path)
    result = run(tmp_path, {"HC_CODESIGN": str(fake_codesign(tmp_path))}, final=final)
    assert result.returncode == 0, result.stderr
    assert not (final / "Contents/marker").exists()
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("final.app")) == ["final.app"]


def test_the_entitlements_file_grants_exactly_audio_input() -> None:
    """fix-mic-entitlement: one key, true. No sandbox, no cs.* runtime exceptions (allow-jit,
    disable-library-validation, ...), no other resource access."""
    assert plistlib.loads(ENTITLEMENTS.read_bytes()) == AUDIO_INPUT


def test_a_missing_entitlements_file_is_refused_before_signing(tmp_path: Path) -> None:
    app = staged(tmp_path)
    codesign = fake_codesign(tmp_path)
    result = run(
        tmp_path, {"HC_CODESIGN": str(codesign), "HC_SIGN_ENTITLEMENTS": str(tmp_path / "missing.plist")}
    )
    assert result.returncode == 2 and "entitlements" in result.stderr
    assert not app.exists() and not (tmp_path / "codesign.log").exists()


def test_entitlements_override_is_honoured_only_under_a_test_root(tmp_path: Path) -> None:
    """Like HC_CODESIGN: outside a test root or dry run, the committed file is always the one signed in."""
    staged(tmp_path)
    other = tmp_path / "other.plist"
    other.write_bytes(plistlib.dumps({"com.apple.security.cs.allow-jit": True}))
    dry = run(tmp_path, {"HC_SIGNING_DRY_RUN": "1", "HC_SIGN_ENTITLEMENTS": str(other)})
    assert dry.returncode == 0 and f"--entitlements {ENTITLEMENTS} " in dry.stdout


def entitlements_of(app: Path) -> dict[str, object]:
    out = subprocess.run(
        ["/usr/bin/codesign", "-d", "--entitlements", "-", "--xml", str(app)],
        capture_output=True,
        timeout=30,
        check=True,
    ).stdout
    return plistlib.loads(out) if out.strip() else {}


def test_a_real_signature_carries_audio_input_and_the_hardened_runtime(tmp_path: Path) -> None:
    """The real /usr/bin/codesign ad-hoc signs a throwaway bundle (offline, like the test above); its
    signature then holds exactly the audio-input entitlement, with the runtime flag still set."""
    app = staged(tmp_path)
    (app / "Contents/MacOS").mkdir()
    shutil.copy("/usr/bin/true", app / "Contents/MacOS/HCMenuBar")
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps({**info, "CFBundleExecutable": "HCMenuBar"}))
    final = tmp_path / "final.app"
    result = run(tmp_path, {"HC_CODESIGN": "/usr/bin/codesign", "no_test_root": "1"}, final=final)
    assert result.returncode == 0, result.stderr
    assert entitlements_of(final) == AUDIO_INPUT
    flags = subprocess.run(
        ["/usr/bin/codesign", "-dv", str(final)], capture_output=True, text=True, timeout=30, check=True
    ).stderr
    assert "flags=0x10002(adhoc,runtime)" in flags


@pytest.mark.skipif(
    not (ROOT / "app/.build/handcuffs-dev.app").is_dir(), reason="needs `make app-dev` (local build only)"
)
def test_the_built_dev_bundle_carries_exactly_audio_input() -> None:
    assert entitlements_of(ROOT / "app/.build/handcuffs-dev.app") == AUDIO_INPUT
