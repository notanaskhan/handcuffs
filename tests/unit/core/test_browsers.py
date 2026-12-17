"""F030 security review LOW: known browsers (static package data) get no UI language at the gate."""

import pytest

from hc.core.browsers import browsers, is_browser


def test_the_list_covers_the_major_browsers() -> None:
    assert {"com.apple.safari", "com.google.chrome", "org.mozilla.firefox", "company.thebrowser.browser",
            "com.microsoft.edgemac", "com.brave.browser", "com.operasoftware.opera",
            "com.vivaldi.vivaldi"} <= browsers()  # fmt: skip


@pytest.mark.parametrize(("bundle", "want"), [("com.apple.Safari", True), ("COM.GOOGLE.CHROME", True),
                                              ("com.apple.Notes", False),
                                              ("dev.hcfixture.FixtureApp", False)])  # fmt: skip
def test_is_browser(bundle: str, want: bool) -> None:
    assert is_browser(bundle) is want
