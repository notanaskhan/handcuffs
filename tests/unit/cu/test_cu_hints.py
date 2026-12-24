"""ADR 0081 item 8: the open_url examples live in the hints data file, not in the prompt code; with hints off
(HC_HINTS=0) the prompt keeps the same rule without them."""

import pytest

from hc.cu import hints, prompt


def test_the_prompt_carries_the_hint_examples_when_on() -> None:
    urls = hints.examples(True)
    assert urls and all(u.startswith("https://") for u in urls)
    assert all(u in prompt.system(urls) for u in urls)
    assert "{open_url}" not in prompt.system(urls)


def test_hints_off_keeps_the_rule_without_examples(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_HINTS", "0")
    assert hints.examples() == () and not hints.enabled()
    bare = prompt.system(hints.examples())
    assert "`open_url` with the full address" in bare and "https://" not in bare
    monkeypatch.setenv("HC_HINTS", "on")
    assert hints.enabled()


def test_the_shipped_system_prompt_is_built_from_the_hints_file() -> None:
    assert prompt.system(hints.examples()) == prompt.SYSTEM
