"""F139: the offline guard is nesting-safe. An inner install/uninstall never takes down the outer one
(pytest's)."""

import socket

import pytest

import offline_guard


def guarded() -> bool:
    try:
        socket.create_connection(("127.0.0.1", 9), timeout=0.2)
    except offline_guard.OfflineError:
        return True
    except OSError:
        return False
    return False


def test_active_under_pytest() -> None:
    assert offline_guard.active() and guarded()


def test_inner_install_and_uninstall_leave_the_outer_guard_on() -> None:
    first = offline_guard.install()
    second = offline_guard.install()
    offline_guard.uninstall(second)
    assert offline_guard.active() and guarded()
    offline_guard.uninstall(first)
    assert offline_guard.active() and guarded()  # pytest's own token still holds it


def test_a_token_can_be_returned_only_once() -> None:
    token = offline_guard.install()
    offline_guard.uninstall(token)
    with pytest.raises(ValueError):
        offline_guard.uninstall(token)
    with pytest.raises(ValueError):
        offline_guard.uninstall(object())
    assert offline_guard.active()


class Target:
    def f(self) -> None:
        pass


def test_patched_is_false_when_a_target_was_swapped() -> None:
    """On a throwaway object, never the real socket module."""

    def wrapper() -> None:
        pass

    def stand_in() -> None:
        pass

    obj = Target()
    obj.f = wrapper  # type: ignore[method-assign]
    assert offline_guard.patched({(obj, "f"): wrapper})
    obj.f = stand_in  # type: ignore[method-assign]
    assert not offline_guard.patched({(obj, "f"): wrapper})
    assert not offline_guard.patched({})
