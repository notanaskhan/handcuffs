"""F101 + F106 app/Support/sign.sh: mode precedence, refusals, the exact codesign argv, the mode recorded
before signing, a failed sign/verify/check leaving no bundle at the final path and the previous one
untouched (M28), and F106's self-signed path (identity by SHA-1, the post-sign DR / runtime / entitlement
checks, --preflight). Offline: every run goes through signing_fakes (fake codesign and security; no
keychain is ever touched)."""

import plistlib
import shutil
import subprocess
from pathlib import Path

import pytest

from unit.tools.signing_fakes import (
    ADHOC_FLAGS,
    BUNDLE_ID,
    CDHASH_DR,
    CLIENT_ENTITLEMENTS,
    ENTITLEMENTS,
    NAME,
    ROOT,
    SHA1,
    SIGN,
    STABLE_DR,
    Fakes,
    bundle,
    install,
    listing,
    run,
    run_outside_test_root,
    tree_bytes,
)

# fix-mic-entitlement: the hardened runtime refuses the microphone prompt without this one resource-access
# entitlement (tccd: "Policy disallows prompt"). ADR 0085 (security pass 2026-12-25): plus the calendars and
# address book resource-access keys (EventKit, Contacts; TCC still prompts). Nothing broader is signed in.
PERSONAL = {"com.apple.security.personal-information.calendars": True,
            "com.apple.security.personal-information.addressbook": True}  # fmt: skip
AUDIO_INPUT = {"com.apple.security.device.audio-input": True, **PERSONAL}
ADHOC = "mode=adhoc\nnotarize=off\n"
ADHOC_ARGV = f"--force --sign - --options runtime --entitlements {ENTITLEMENTS} --timestamp=none"


@pytest.fixture
def fakes(tmp_path: Path) -> Fakes:
    return install(tmp_path)


def keychain(fakes: Fakes) -> str:
    return f"{fakes.home}/Library/Keychains/login.keychain-db"


def self_signed_argv(fakes: Fakes) -> str:
    return (
        f"--force --sign {SHA1} --keychain {keychain(fakes)} --options runtime "
        f"--entitlements {ENTITLEMENTS} --timestamp=none"
    )


def staged(fakes: Fakes, stage: str = "handcuffs-dev.AAAAAA", **kw: object) -> Path:
    return bundle(fakes.build_root / stage, **kw)  # type: ignore[arg-type]


def sign(
    fakes: Fakes, app: Path, final: Path | None = None, **kw: object
) -> subprocess.CompletedProcess[str]:
    return run(SIGN, fakes, [str(app), str(final or fakes.tmp / "final.app")], **kw)  # type: ignore[arg-type]


def test_adhoc_dry_run_prints_every_step_in_order_and_changes_nothing(fakes: Fakes) -> None:
    app = staged(fakes)
    result = sign(fakes, app, conf=ADHOC, env={"HC_SIGNING_DRY_RUN": "1"})
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0] == "signing: adhoc (from signing.conf)"
    assert [line.split(" ")[0] for line in lines[1:]] == ["plist", "sign", "verify", "move"]
    assert lines[2] == f"sign {fakes.codesign} {ADHOC_ARGV} {app}"
    assert lines[3] == f"verify {fakes.codesign} --verify --strict {app}"
    assert "ad hoc: macOS privacy grants reset on every rebuild (ADR 0057)" in result.stderr
    assert plistlib.loads((app / "Contents/Info.plist").read_bytes())["HCSigningMode"] == ""
    assert not fakes.security_log.exists()  # ad hoc never asks the keychain anything


@pytest.mark.parametrize(
    ("env", "conf", "expected"),
    [
        ({}, None, "adhoc (from default)"),
        ({}, "mode=self-signed:handcuffs dev\n", "self-signed:handcuffs dev (from signing.conf)"),
        ({"HC_SIGNING_MODE": "adhoc"}, "mode=self-signed:x\n", "adhoc (from environment)"),
        (
            {"HC_SIGNING_MODE": "self-signed:handcuffs dev"},
            "mode=adhoc\n",
            "self-signed:handcuffs dev (from environment)",
        ),
    ],
)
def test_precedence_env_then_conf_then_default(
    fakes: Fakes, env: dict[str, str], conf: str | None, expected: str
) -> None:
    staged(fakes)
    app = fakes.build_root / "handcuffs-dev.AAAAAA/handcuffs-dev.app"
    result = sign(fakes, app, conf=conf, env={"HC_SIGNING_DRY_RUN": "1", **env})
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[0] == f"signing: {expected}"


def test_self_signed_dry_run_names_the_identity_by_hash_and_the_expected_dr(fakes: Fakes) -> None:
    app = staged(fakes)
    result = sign(fakes, app, env={"HC_SIGNING_DRY_RUN": "1"})
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert [line.split(" ")[0] for line in lines] == [
        "signing:", "identity", "expect", "plist", "sign", "verify", "check", "check", "check", "move",
    ]  # fmt: skip
    assert lines[1] == f"identity {SHA1} ({NAME})"
    assert lines[2] == f"expect {STABLE_DR}"
    assert lines[4] == f"sign {fakes.codesign} {self_signed_argv(fakes)} {app}"
    assert fakes.security_log.read_text().splitlines() == [f"find-identity -p codesigning {keychain(fakes)}"]


def test_two_builds_sign_with_identical_inputs_and_expect_the_identical_dr(fakes: Fakes) -> None:
    """Step 2 (§ 2.1): two builds from different staging dirs, with different executables and versions, give
    codesign the same argv apart from the staged path, and expect the same DR. Then real runs (fake codesign
    printing the probe's literal DR) pass the post-sign check for both."""
    a = staged(fakes, "handcuffs-dev.AAAAAA", exe=b"build one", CFBundleVersion="1", HCBrainExecutable="/a")
    b = staged(fakes, "handcuffs-dev.BBBBBB", exe=b"build two!", CFBundleVersion="2", HCBrainExecutable="/b")
    outs = [sign(fakes, app, env={"HC_SIGNING_DRY_RUN": "1"}).stdout for app in (a, b)]
    norm = [out.replace(str(app), "<staged>") for out, app in zip(outs, (a, b), strict=True)]
    assert norm[0] == norm[1]
    for out in norm:
        sign_line = next(line for line in out.splitlines() if line.startswith("sign "))
        assert sign_line == f"sign {fakes.codesign} {self_signed_argv(fakes)} <staged>"
        assert not {"-r", "--requirements", "--identifier"} & set(sign_line.split())
        assert f"expect {STABLE_DR}" in out.splitlines()
    for app in (a, b):
        final = fakes.tmp / "final.app"
        result = sign(fakes, app, final=final)
        assert result.returncode == 0, result.stderr
        assert (
            plistlib.loads((final / "Contents/Info.plist").read_bytes())["HCSigningMode"]
            == f"self-signed:{NAME}"
        )
    signs = [line for line in fakes.codesign_log.read_text().splitlines() if line.startswith("--force")]
    assert [s.rsplit(" ", 1)[0] for s in signs] == [self_signed_argv(fakes)] * 2


@pytest.mark.parametrize(
    ("codesign", "why"),
    [
        ({"dr_code": 1}, "dr exits non-zero"),
        ({"dr": ""}, "empty output"),
        ({"dr": CDHASH_DR}, "cdhash"),
        ({"dr": STABLE_DR.replace(SHA1.lower(), "0" * 40)}, "another leaf"),
        ({"dr": STABLE_DR.replace(BUNDLE_ID, "dev.evil.app")}, "wrong identifier"),
        ({"dr": f'designated => identifier "{BUNDLE_ID}" and certificate leaf[subject.CN] = "{NAME}"'}, "CN"),
        ({"dr": STABLE_DR + ' or cdhash H"' + "1" * 40 + '"'}, "a longer DR"),
        ({"flags": ADHOC_FLAGS.replace("adhoc,runtime", "adhoc")}, "no runtime"),
        ({"entitlements": None}, "no entitlements"),
        ({"sign_code": 1}, "sign fails"),
        ({"verify_code": 1}, "verify fails"),
    ],
)
def test_self_signed_post_sign_failures_keep_the_previous_bundle(
    fakes: Fakes, codesign: dict[str, object], why: str
) -> None:
    final = fakes.tmp / "final.app"
    (final / "Contents").mkdir(parents=True)
    (final / "Contents/marker").write_text("previous")
    before = tree_bytes(fakes.tmp / "final.app")
    fakes.set_codesign(**codesign)  # type: ignore[arg-type]
    app = staged(fakes)
    result = sign(fakes, app, final=final)
    assert result.returncode == 2, why
    assert not app.exists(), why
    assert tree_bytes(final) == before, why
    assert sorted(p.name for p in fakes.tmp.iterdir() if p.name.startswith("final.app")) == ["final.app"]


def test_wider_entitlements_are_refused(fakes: Fakes) -> None:
    wide = fakes.tmp / "wide.plist"
    wide.write_bytes(plistlib.dumps({**AUDIO_INPUT, "com.apple.security.cs.allow-jit": True}))
    fakes.set_codesign(entitlements=wide)
    app = staged(fakes)
    result = sign(fakes, app)
    assert result.returncode == 2 and "entitlements" in result.stderr and not app.exists()


def test_a_hash_that_matches_apart_from_case_is_accepted(fakes: Fakes) -> None:
    fakes.set_codesign(dr=STABLE_DR.replace(SHA1.lower(), SHA1))
    result = sign(fakes, staged(fakes))
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("bundle_id", ["", 'dev.handcuffs.app" or true', "-dev", "dev handcuffs"])
def test_a_bad_staged_bundle_id_is_refused_before_codesign(fakes: Fakes, bundle_id: str) -> None:
    app = staged(fakes, CFBundleIdentifier=bundle_id)
    result = sign(fakes, app)
    assert result.returncode == 2 and "bundle id" in result.stderr
    assert not fakes.codesign_log.exists()


def test_a_missing_identity_fails_and_names_the_human_step(fakes: Fakes) -> None:
    fakes.set_identities(listing())
    app = staged(fakes)
    result = sign(fakes, app)
    assert result.returncode == 2 and not app.exists()
    assert "a human runs 'make sign-identity' once" in result.stderr
    assert "HC_SIGNING_MODE=adhoc" in result.stderr
    assert not fakes.codesign_log.exists()


def test_preflight_checks_mode_and_identity_and_touches_nothing(fakes: Fakes) -> None:
    app = staged(fakes)
    before = tree_bytes(fakes.build_root)
    ok = run(SIGN, fakes, ["--preflight"])
    assert ok.returncode == 0, ok.stderr
    fakes.set_identities(listing())
    missing = run(SIGN, fakes, ["--preflight"])
    assert missing.returncode == 2 and "make sign-identity" in missing.stderr
    bad = run(SIGN, fakes, ["--preflight"], conf="mode=developer-id\n")
    assert bad.returncode == 2 and "arrives with F158" in bad.stderr
    adhoc = run(SIGN, fakes, ["--preflight"], conf=ADHOC)
    assert adhoc.returncode == 0
    assert tree_bytes(fakes.build_root) == before and app.exists()
    assert not fakes.codesign_log.exists()


@pytest.mark.parametrize(
    ("env", "conf", "message"),
    [
        ({"HC_SIGNING_MODE": "developer-id"}, None, "arrives with F158"),
        ({}, "mode=adhoc\nnotarize=on\n", "arrives with F158"),
        ({"HC_SIGNING_MODE": "self-signed:-v"}, None, "may not start with '-'"),
        ({"HC_SIGNING_MODE": "self-signed:--deep"}, None, "may not start with '-'"),
        ({"HC_SIGNING_MODE": "self-signed:"}, None, "needs an identity name"),
        ({"HC_SIGNING_MODE": "self-signed:a\nb"}, None, "is one line"),
        ({"HC_SIGNING_MODE": "self-signed:handcuffs dev; rm -rf /"}, None, "may contain only"),
        ({"HC_SIGNING_MODE": "something"}, None, "unknown signing mode"),
        ({}, "mode=adhoc\nidentity=x\n", "only mode= and notarize="),
    ],
)
def test_refusals_exit_2_and_delete_the_staged_bundle(
    fakes: Fakes, env: dict[str, str], conf: str | None, message: str
) -> None:
    app = staged(fakes)
    result = sign(fakes, app, conf=conf, env=env)
    assert result.returncode == 2 and message in result.stderr
    assert not app.exists() and not (fakes.tmp / "final.app").exists()


def test_an_adhoc_run_records_the_mode_before_signing_then_moves(fakes: Fakes) -> None:
    fakes.set_codesign(dr=CDHASH_DR, flags=ADHOC_FLAGS, authority="-")
    app = staged(fakes)
    result = sign(fakes, app, conf=ADHOC)
    assert result.returncode == 0, result.stderr
    final = fakes.tmp / "final.app"
    assert not app.exists()
    assert plistlib.loads((final / "Contents/Info.plist").read_bytes())["HCSigningMode"] == "adhoc"
    log = fakes.codesign_log.read_text().splitlines()
    assert log[0] == f"{ADHOC_ARGV} {app}"
    assert log[1] == "adhoc"  # the plist already said adhoc when codesign ran
    assert log[2] == f"--verify --strict {app}"
    assert len(log) == 3  # ad hoc has no DR check: its DR is a cdhash by nature


def test_a_successful_swap_replaces_the_previous_bundle_and_leaves_nothing_aside(fakes: Fakes) -> None:
    final = fakes.tmp / "final.app"
    (final / "Contents").mkdir(parents=True)
    (final / "Contents/marker").write_text("previous")
    result = sign(fakes, staged(fakes), final=final)
    assert result.returncode == 0, result.stderr
    assert not (final / "Contents/marker").exists()
    assert sorted(p.name for p in fakes.tmp.iterdir() if p.name.startswith("final.app")) == ["final.app"]


def test_a_refusal_never_deletes_outside_the_build_root(fakes: Fakes) -> None:
    app = bundle(fakes.tmp / "elsewhere")
    result = sign(fakes, app, env={"HC_SIGNING_MODE": "developer-id"})
    assert result.returncode == 2 and app.exists()


def test_the_committed_conf_is_self_signed_and_holds_no_secret() -> None:
    text = (ROOT / "app/Support/signing.conf").read_text()
    keys = [line.split("=", 1)[0] for line in text.splitlines() if line and not line.startswith("#")]
    assert keys == ["mode", "notarize"]
    assert f"mode=self-signed:{NAME}\n" in text and "notarize=off" in text


def test_the_bundle_plist_is_an_accessory_app_with_the_placeholder_id() -> None:
    info = plistlib.loads((ROOT / "app/Support/HCMenuBar-Info.plist").read_bytes())
    assert info["LSUIElement"] is True and info["CFBundleIdentifier"] == BUNDLE_ID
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
        # ADR 0085: the integrations' permission prompts (asked only when first needed)
        "NSCalendarsFullAccessUsageDescription",
        "NSRemindersFullAccessUsageDescription",
        "NSContactsUsageDescription",
    }
    assert info["NSMicrophoneUsageDescription"].startswith("handcuffs listens only while you hold")
    assert info["HCBrainExecutable"] == "" and info["HCSigningMode"] == ""  # filled by the scripts only


def test_the_entitlements_file_grants_exactly_audio_input() -> None:
    """fix-mic-entitlement: audio input, plus (ADR 0085) calendars and the address book, all true. No sandbox,
    no cs.* exceptions, no other resource access. hc-client's file has exactly the two personal keys."""
    assert plistlib.loads(ENTITLEMENTS.read_bytes()) == AUDIO_INPUT
    assert plistlib.loads(CLIENT_ENTITLEMENTS.read_bytes()) == PERSONAL


def test_a_missing_entitlements_file_is_refused_before_signing(fakes: Fakes) -> None:
    app = staged(fakes)
    result = sign(fakes, app, conf=ADHOC, env={"HC_SIGN_ENTITLEMENTS": str(fakes.tmp / "missing.plist")})
    assert result.returncode == 2 and "entitlements" in result.stderr
    assert not app.exists() and not fakes.codesign_log.exists()


def plain_bundle(tmp: Path) -> Path:
    app = tmp / "staging/handcuffs-dev.app"
    (app / "Contents/MacOS").mkdir(parents=True)
    (app / "Contents/Info.plist").write_bytes(
        plistlib.dumps(
            {"HCSigningMode": "", "CFBundleIdentifier": BUNDLE_ID, "CFBundleExecutable": "HCMenuBar"}
        )
    )
    shutil.copy("/usr/bin/true", app / "Contents/MacOS/HCMenuBar")
    return app


def test_outside_a_test_root_hc_codesign_and_entitlement_overrides_are_ignored(tmp_path: Path) -> None:
    """Security review LOW (F101): without a test root, the real /usr/bin/codesign ad hoc signs this throwaway
    temp bundle (offline, no keychain) whatever HC_CODESIGN says, with the committed entitlements; a refusal
    outside app/.build never deletes the staged bundle."""
    fakes = install(tmp_path / "f")
    app = plain_bundle(tmp_path)
    other = tmp_path / "other.plist"
    other.write_bytes(plistlib.dumps({"com.apple.security.cs.allow-jit": True}))
    env = {
        "HC_SIGNING_MODE": "adhoc",
        "HC_CODESIGN": str(fakes.codesign),
        "HC_SIGN_ENTITLEMENTS": str(other),
    }
    result = run_outside_test_root(SIGN, [str(app), str(tmp_path / "final.app")], tmp_path, env)
    assert result.returncode == 0, result.stderr
    assert not fakes.codesign_log.exists()
    assert entitlements_of(tmp_path / "final.app") == AUDIO_INPUT
    flags = subprocess.run(
        ["/usr/bin/codesign", "-dv", str(tmp_path / "final.app")],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stderr
    assert "flags=0x10002(adhoc,runtime)" in flags


def entitlements_of(app: Path) -> dict[str, object]:
    out = subprocess.run(
        ["/usr/bin/codesign", "-d", "--entitlements", "-", "--xml", str(app)],
        capture_output=True,
        timeout=30,
        check=True,
    ).stdout
    return plistlib.loads(out) if out.strip() else {}


@pytest.mark.skipif(
    not (ROOT / "app/.build/handcuffs-dev.app").is_dir(), reason="needs `make app-dev` (local build only)"
)
def test_the_built_dev_bundle_carries_exactly_audio_input() -> None:
    assert entitlements_of(ROOT / "app/.build/handcuffs-dev.app") == AUDIO_INPUT


def with_client(fakes: Fakes) -> Path:
    app = staged(fakes)
    client = app / "Contents/MacOS/hc-client"
    client.write_bytes(b"\xcf\xfa\xed\xfe" + b"\0" * 12)
    client.chmod(0o755)
    return app


def test_hc_client_is_checked_for_exactly_its_own_entitlements(fakes: Fakes) -> None:
    """ADR 0085 (security pass 2026-12-25): in self-signed mode hc-client's signed entitlements must be
    exactly app/Support/HCClient.entitlements (calendars, address book); anything wider refuses the bundle."""
    ok = with_client(fakes)
    result = sign(fakes, ok)
    assert result.returncode == 0, result.stderr
    wide = fakes.tmp / "client-wide.plist"
    wide.write_bytes(plistlib.dumps({**PERSONAL, "com.apple.security.cs.disable-library-validation": True}))
    fakes.set_codesign(client_entitlements=wide)
    app = with_client(fakes)
    refused = sign(fakes, app)
    assert (
        refused.returncode == 2 and "hc-client's signed entitlements" in refused.stderr and not app.exists()
    )
