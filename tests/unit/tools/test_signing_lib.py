"""F106 app/Support/signing-lib.sh (docs/sprints/F106.md § 1.1): the exact-name identity resolver (T3), the
name rules under any caller locale (T4), the tool-path refusals that keep every test away from the real
keychain (T5, N1), and the DR reader. The library is sourced; only fakes run."""

from pathlib import Path

import pytest

from unit.tools.signing_fakes import NAME, SHA1, STABLE_DR, Fakes, install, lib_call, listing

OTHER = "0123456789ABCDEF0123456789ABCDEF01234567"


@pytest.fixture
def fakes(tmp_path: Path) -> Fakes:
    return install(tmp_path)


def resolve(fakes: Fakes, text: str, name: str = NAME) -> tuple[int, str, str]:
    fakes.set_identities(text)
    result = lib_call(fakes, f'hc_tool_paths || exit 9\nhc_resolve_identity "{name}"')
    return result.returncode, result.stdout.strip(), result.stderr


@pytest.mark.parametrize(
    "rows",
    [
        [(SHA1, NAME, "CSSMERR_TP_NOT_TRUSTED")],
        [(SHA1, NAME, "")],
        [(SHA1, NAME, "CSSMERR_TP_NOT_TRUSTED"), (SHA1, NAME, "CSSMERR_TP_NOT_TRUSTED")],  # two keychains
        [(OTHER, f"{NAME} 2", ""), (SHA1, NAME, ""), (OTHER, f"x{NAME}", ""), (OTHER, "Handcuffs Dev", "")],
    ],
)
def test_exactly_one_exact_match_resolves_to_its_hash(fakes: Fakes, rows: list[tuple[str, str, str]]) -> None:
    code, out, err = resolve(fakes, listing(*rows))
    assert (code, out) == (0, SHA1), err
    assert fakes.security_log.read_text().strip().startswith("find-identity -p codesigning ")
    assert " -v" not in fakes.security_log.read_text()


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [(OTHER, f"{NAME} 2", ""), (OTHER, f"x{NAME}", ""), (OTHER, "Handcuffs Dev", "")],
    ],
)
def test_no_exact_match_names_the_human_step(fakes: Fakes, rows: list[tuple[str, str, str]]) -> None:
    code, out, err = resolve(fakes, listing(*rows))
    assert code == 2 and out == ""
    assert f"no code-signing identity named '{NAME}' in the login keychain" in err
    assert "a human runs 'make sign-identity' once at the Mac" in err


def test_a_name_only_under_valid_identities_does_not_count(fakes: Fakes) -> None:
    text = listing().replace(
        "     0 valid identities found", f'  1) {SHA1} "{NAME}"\n     1 valid identities found'
    )
    code, _, err = resolve(fakes, text)
    assert code == 2 and "no code-signing identity" in err


def test_two_different_hashes_are_refused(fakes: Fakes) -> None:
    code, out, err = resolve(fakes, listing((SHA1, NAME, ""), (OTHER, NAME, "CSSMERR_TP_NOT_TRUSTED")))
    assert code == 2 and out == "" and f"2 identities named '{NAME}'; keep one" in err


@pytest.mark.parametrize(
    ("suffix", "message"),
    [
        ("CSSMERR_TP_CERT_EXPIRED", "has expired"),
        ("CSSMERR_TP_CERT_REVOKED", "CSSMERR_TP_CERT_REVOKED"),
    ],
)
def test_an_unusable_certificate_is_refused_with_its_status(fakes: Fakes, suffix: str, message: str) -> None:
    code, out, err = resolve(fakes, listing((SHA1, NAME, suffix)))
    assert code == 2 and out == "" and message in err


def test_a_failing_lookup_is_refused(fakes: Fakes) -> None:
    fakes.security.write_text("#!/bin/sh\nexit 1\n")
    code, out, _ = resolve(fakes, "")
    assert code == 2 and out == ""


@pytest.mark.parametrize("name", [NAME, "hc-dev_1.0", "A", "x.y"])
def test_good_names_pass(fakes: Fakes, name: str) -> None:
    result = lib_call(fakes, f'hc_check_name "{name}"', env={"LC_ALL": "en_US.UTF-8"})
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("", "needs an identity name"),
        ("-v", "may not start with '-'"),
        ("a\nb", "is one line"),
        ("handcuffs dev; rm -rf /", "may contain only"),
        ('a"b', "may contain only"),
        ("ä", "may contain only"),
        ("x ", "may contain only"),
        ("x\r", "may contain only"),
        ("a" * 65, "may contain only"),
    ],
)
@pytest.mark.parametrize("locale", ["C", "en_US.UTF-8"])
def test_bad_names_are_refused_under_any_locale(fakes: Fakes, name: str, message: str, locale: str) -> None:
    script = fakes.tmp / "name.txt"
    script.write_text(name)
    result = lib_call(
        fakes, f'n="$(cat "{script}"; printf x)"; hc_check_name "${{n%x}}"', env={"LC_ALL": locale}
    )
    assert result.returncode == 2 and message in result.stderr


@pytest.mark.parametrize(
    ("bundle_id", "ok"),
    [
        ("dev.handcuffs.app", True),
        ("A-b.C", True),
        ("", False),
        ("-x", False),
        ('a" or 1', False),
        ("a b", False),
    ],
)
def test_bundle_ids(fakes: Fakes, bundle_id: str, ok: bool) -> None:
    result = lib_call(fakes, f"hc_check_bundle_id '{bundle_id}'")
    assert (result.returncode == 0) is ok


def test_the_expected_dr_is_the_probe_form(fakes: Fakes) -> None:
    result = lib_call(fakes, f'hc_expected_dr dev.handcuffs.app "{SHA1}"')
    assert "designated => " + result.stdout.strip() == STABLE_DR


@pytest.mark.parametrize(
    ("text", "dr"),
    [
        (STABLE_DR + "\n", STABLE_DR.removeprefix("designated => ")),
        (STABLE_DR.replace(SHA1.lower(), SHA1) + "\n", STABLE_DR.removeprefix("designated => ")),
        ('# designated => cdhash H"ABCDEF0123456789ABCDEF0123456789ABCDEF01"\n',
         'cdhash H"abcdef0123456789abcdef0123456789abcdef01"'),
        ("Executable=/x\n", ""),
        ("", ""),
    ],
)  # fmt: skip
def test_read_dr_takes_the_designated_line_and_lowercases_hashes_only(
    fakes: Fakes, text: str, dr: str
) -> None:
    path = fakes.tmp / "dr.txt"
    path.write_text(text)
    result = lib_call(fakes, f'hc_read_dr < "{path}"')
    assert result.stdout.strip() == dr
    assert result.returncode == (0 if dr else 1)


# --- T5 / N1: tool paths (nothing runs) -------------------------------------------------------------------


def paths(fakes: Fakes, env: dict[str, str]) -> tuple[int, str, str]:
    result = lib_call(fakes, 'hc_tool_paths || exit $?\necho "$HC_SECURITY_BIN|$HC_OPENSSL_BIN"', env=env)
    return result.returncode, result.stdout.strip(), result.stderr


def test_a_test_root_uses_the_fakes_and_says_so(fakes: Fakes) -> None:
    code, out, err = paths(fakes, {})
    assert (code, out) == (0, f"{fakes.security}|/usr/bin/openssl")
    assert "test root set: tool overrides active" in err


def test_without_a_test_root_the_real_tools_are_used(fakes: Fakes) -> None:
    code, out, err = paths(fakes, {"HC_SIGN_TEST_ROOT": "", "HC_SECURITY": ""})
    assert (code, out, err) == (0, "/usr/bin/security|/usr/bin/openssl", "")


@pytest.mark.parametrize("var", ["HC_SECURITY", "HC_OPENSSL"])
def test_an_override_without_a_test_root_is_refused(fakes: Fakes, var: str) -> None:
    env = {"HC_SIGN_TEST_ROOT": "", "HC_SECURITY": "", var: str(fakes.security)}
    code, out, err = paths(fakes, env)
    assert code == 2 and out == "" and f"{var} is honoured only under HC_SIGN_TEST_ROOT" in err
    assert not fakes.security_log.exists()


def test_a_test_root_without_a_fake_security_is_refused(fakes: Fakes) -> None:
    code, _, err = paths(fakes, {"HC_SECURITY": ""})
    assert code == 2 and "tests must name a fake security" in err


@pytest.mark.parametrize("real", ["/usr/bin/security", "/bin/security", "/System/x/security", "/sbin/s"])
def test_a_test_root_may_not_point_at_a_system_security(fakes: Fakes, real: str) -> None:
    code, _, err = paths(fakes, {"HC_SECURITY": real})
    assert code == 2 and "fake" in err


def test_a_symlinked_fake_security_is_refused(fakes: Fakes) -> None:
    link = fakes.tmp / "security-link"
    link.symlink_to("/usr/bin/security")
    code, _, err = paths(fakes, {"HC_SECURITY": str(link)})
    assert code == 2 and "fake" in err


@pytest.mark.parametrize("var", ["HOME", "TMPDIR"])
def test_a_test_root_needs_home_and_tmpdir_inside_the_test_area(fakes: Fakes, var: str) -> None:
    code, _, err = paths(fakes, {var: "/private/tmp"})
    assert code == 2 and var in err


def test_mode_precedence_and_conf_rules(fakes: Fakes) -> None:
    conf = fakes.tmp / "c.conf"
    conf.write_text("# x\nmode=self-signed:handcuffs dev\nnotarize=off\n")
    snippet = 'hc_read_mode || exit $?\necho "$HC_MODE|$HC_MODE_SOURCE|$HC_NOTARIZE"'
    assert lib_call(fakes, snippet, env={"HC_SIGNING_CONF": str(conf)}).stdout.strip() == (
        "self-signed:handcuffs dev|signing.conf|off"
    )
    env = {"HC_SIGNING_CONF": str(conf), "HC_SIGNING_MODE": "adhoc"}
    assert lib_call(fakes, snippet, env=env).stdout.strip() == "adhoc|environment|off"
    missing = {"HC_SIGNING_CONF": str(fakes.tmp / "none.conf")}
    assert lib_call(fakes, snippet, env=missing).stdout.strip() == "adhoc|default|off"
    conf.write_text("mode=adhoc\nidentity=x\n")
    bad = lib_call(fakes, snippet, env={"HC_SIGNING_CONF": str(conf)})
    assert bad.returncode == 2 and "only mode= and notarize=" in bad.stderr
