"""F174 detectors, pure (contract §1.2, §1.3): each rule, each built-in exemption, the redact split."""

from typing import Any

import pytest

from hc.cli.hygiene import rules
from hc.core import redact
from unit.hygiene.hygiene_kit import AT, PRIV, USERS

# The literal `_SECRETS` source before the F174 split, kept here byte for byte (contract §1.3).
OLD_SECRETS = (
    r"(?i)(?:\b(?:sk|rk)\s*[-_]\s*[a-z0-9_\-]+|\baiza[a-z0-9_\-]+|\bxai-[a-z0-9_\-]+|\bgsk_[a-z0-9_\-]+"
    r"|\bxox[a-z]-[a-z0-9\-]+|\bgh[pousr]_[a-z0-9_]+"
    r"|\bbearer\s*\S+"
    r"|\b[A-Za-z0-9_\-]{0,24}?(?:x-goog-api-key|x-api-key|authorization|api[_-]?key|access[_-]?token|token|secret|password|passwd|pwd"
    r"|key)[\"']?\s*[:=]\s*[\"']?(?:(?:basic|bearer|token)\s+)?[^\s\"',}]+"
    r"|(?:key|token|secret|bearer)[\"']?[\s:=\"']{1,6}[A-Za-z0-9._~+/=\-]{32,}"
    r"|\b[a-z][a-z0-9+.\-]{0,30}://[^\s@]{1,256}@\S*|[A-Za-z0-9_\-]{32,})"
)


def _rules(text: str, **kw: Any) -> list[str]:
    return [h.rule for h in rules.Detectors(**kw).scan(text)]


def test_redact_pattern_unchanged_by_the_split() -> None:
    assert redact._SECRETS.pattern == OLD_SECRETS
    for sub in (redact.KEY_SHAPE_RE, redact.ASSIGNMENT_RE, redact.URL_CREDENTIAL_RE):
        assert sub.flags & 2  # re.IGNORECASE, like the joined pattern


def test_key_shapes_need_a_long_body() -> None:
    assert _rules("sk-ant-" + "a1" * 10) == ["secret.key"]
    assert _rules("use sk-abc here") == []
    assert _rules("ghp_" + "Ab1" * 12) == ["secret.key"]


def test_key_inside_an_assignment_is_a_key() -> None:
    assert _rules("X_API_KEY=sk_test_" + "a1b2" * 6) == ["secret.key"]


@pytest.mark.parametrize(
    "text",
    [
        "AKIA" + "ABCDEFGH12345678",
        "github_pat_" + "a" * 30,
        "glpat-" + "a" * 20,
        "hf_" + "a" * 34,
        "npm_" + "a" * 36,
        "ya29." + "a" * 30,
        "GOCSPX-" + "a" * 28,
        "SG." + "a" * 22 + "." + "b" * 43,
        "eyJ" + "a" * 12 + ".eyJ" + "b" * 12 + "." + "c" * 12,
        "-----BEGIN OPENSSH " + "PRIVATE KEY-----",
        # F174 security LOW 4 (vendor docs checked 2026-12-17, ADR 0028)
        "xapp-1-" + "A0B1C2D3E4F5-1234567890123-" + "ab12" * 8,
        "xoxe.xapp-1-" + "A0B1C2D3E4F5-" + "ab12" * 8,
        "xwfp-" + "ab12" * 8,
        "https://hooks.slack.com/services/" + "T0A1B2C3D4/B0A1B2C3D4/" + "aB1" * 8,
        "whsec_" + "aB1" * 10,
        "1//" + "0g" + "aB1_-" * 8,
        "ABSK" + "QmVkcm9ja0FQSUtleS" + "aB1" * 10,
        "bedrock-api-key-" + "aB1" * 12,
    ],
)
def test_vendor_shapes(text: str) -> None:
    assert _rules(f"x {text} y") == ["secret.key"]


def test_url_credentials() -> None:
    assert _rules(f"https://admin:hunter2{AT}db.internal") == ["secret.key"]
    assert _rules(f"ssh://git{AT}host") == []
    assert _rules(f"https://user:${{PW}}{AT}h") == []
    assert _rules(f"https://user:pass{AT}h") == []
    assert _rules(f"https://user:***{AT}h") == []
    assert _rules(f"https://u:<pw>{AT}h") == []
    assert _rules(f"https://u:abc{AT}h") == []  # under 4 characters


def test_assignment_values() -> None:
    assert _rules('password = "Qx81bbaa29cc"') == ["secret.assign"]
    assert _rules('password="p' + AT + 'ss,w0rd!x9z{q}"') == ["secret.assign"]
    assert _rules("Authorization: Bearer abc123def456ghi") == ["secret.assign"]
    for code in (
        "token = self._token",
        "api_key=<your key>",
        "secret: ${SECRET_VALUE_1}",
        "token = tokens[0]",
    ):
        assert _rules(code) == [], code
    assert _rules("password = 'xxxxxxxx1234'") == []
    assert _rules("password = 'short1'") == []


def test_assignment_value_is_the_whole_punctuated_value() -> None:
    [hit] = rules.Detectors().scan('pwd: "a1,b2}c3!d4' + AT + 'e5"')
    assert hit.value == "a1,b2}c3!d4" + AT + "e5"


def test_env_values() -> None:
    assert _rules("x plainvalue123456 y", env_values=("plainvalue123456",)) == ["secret.env"]
    assert _rules("x plainvalue123456 y") == []


def test_emails_and_exemptions() -> None:
    assert _rules(f"jane{AT}acme-corp.dev") == ["pii.email"]
    assert _rules(f"jane.noreply{AT}acme-corp.dev") == ["pii.email"]
    for ok in (
        f"1+x{AT}users.noreply.github.com",
        f"noreply{AT}anthropic.com",
        f"no-reply{AT}corp.dev",
        f"user{AT}example.com",
        f"a{AT}mail.example.org",
        f"a{AT}host.test",
        f"a{AT}x.invalid",
        f"git{AT}github.com",
        f"icon{AT}2x.png",
    ):
        assert _rules(ok) == [], ok


def test_email_inside_a_file_name() -> None:
    [hit] = rules.Detectors().scan(f"docs/jane{AT}acme-corp.dev.md")
    assert hit.value == f"jane{AT}acme-corp.dev"


def test_names() -> None:
    names = rules.compile_names(["Zorblax Quentworth"])
    assert _rules("met zorblax   QUENTWORTH today", names=names) == ["pii.name"]
    assert _rules("zorblaxquentworth", names=names) == []


def test_local_paths_and_exemptions() -> None:
    for bad in (
        f"{USERS}someone/x",
        "/" + "home/someone/x",
        "C:\\" + "Users\\someone",
        f"{PRIV}tmp/abc",
        f"{PRIV}var/folders/x",
    ):
        assert _rules(bad) == ["path.local"], bad
    assert _rules("/" + "var/folders/ab/x") == ["path.local"]
    assert _rules(f"file://{USERS}someone/x") == ["path.local"]
    for ok in (
        f"{USERS}Shared/x",
        f"{USERS}$USER/x",
        f"{USERS}${{USER}}/x",
        f"{USERS}<name>/x",
        f"{USERS}.../x",
        f"{USERS}you/x",
        "~/x",
        f"app{USERS}someone",
        f"{PRIV}tmp/...",
    ):
        assert _rules(ok) == [], ok


def test_binary_skips_assignments() -> None:
    text = 'password = "Qx81bbaa29cc"'
    assert _rules(text) == ["secret.assign"]
    assert [h.rule for h in rules.Detectors().scan(text, binary=True)] == []


def test_line_numbers_and_folding() -> None:
    hits = rules.Detectors().scan(f"a\nb\n{USERS}some\u200bone\n")
    assert [(h.rule, h.line) for h in hits] == [("path.local", 3)]


def test_mask() -> None:
    det = rules.Detectors()
    assert det.mask(f"docs/jane{AT}acme-corp.dev.md") == "docs/[redacted].md"
    assert det.mask("docs/plain.md") == "docs/plain.md"
    assert det.mask(f"d/jane{AT}acme-corp.dev\u200b") == "[redacted]"  # folding changed the text
