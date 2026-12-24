"""ADR 0085 (security pass 2026-12-25): sign.sh signs hc-client with its own entitlements file (calendars and
the address book, resource access only) and, in self-signed mode, checks them exactly. Offline: fake tools."""

import plistlib
from pathlib import Path

import pytest

from unit.tools.signing_fakes import Fakes, install
from unit.tools.test_sign_script import PERSONAL, sign, staged


@pytest.fixture
def fakes(tmp_path: Path) -> Fakes:
    return install(tmp_path)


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
