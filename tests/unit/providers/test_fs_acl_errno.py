"""F090 (F088 security note): `has_extended_acl` refuses (None) when `acl_get_entry` fails with an errno other
than EINVAL. libSystem is replaced by a fake whose functions set the C errno through `ctypes.set_errno`."""

import ctypes
import errno
from typing import Any

import pytest

from hc.providers import fs_acl


class FakeLib:
    """`acl_get_fd_np` returns a non-NULL ACL; `acl_get_entry` returns `entry_rc` with `entry_errno` set."""

    def __init__(self, entry_rc: int, entry_errno: int = 0) -> None:
        self.entry_rc = entry_rc
        self.entry_errno = entry_errno
        self.freed: list[int] = []

    def acl_get_fd_np(self, fd: int, kind: int) -> int:
        assert kind == fs_acl.ACL_TYPE_EXTENDED
        return 0x1000

    def acl_get_entry(self, acl: int, which: int, entry: Any) -> int:
        assert which == fs_acl.ACL_FIRST_ENTRY
        ctypes.set_errno(self.entry_errno)
        return self.entry_rc

    def acl_free(self, acl: int) -> int:
        self.freed.append(acl)
        ctypes.set_errno(0)  # a later call may reset errno: the check must read it before acl_free
        return 0


@pytest.mark.parametrize(
    ("rc", "err", "expected"),
    [
        (0, 0, True),  # an entry: the file has an ACL
        (-1, errno.EINVAL, False),  # an empty ACL: no entry to get
        (-1, errno.EIO, None),  # anything else: can't tell, refuse
        (-1, errno.ENOMEM, None),
        (-1, errno.EBADF, None),
        (-1, 0, None),  # failed without an errno
        (1, 0, None),  # an undocumented return value
    ],
)
def test_acl_get_entry_errno(
    monkeypatch: pytest.MonkeyPatch, rc: int, err: int, expected: bool | None
) -> None:
    lib = FakeLib(rc, err)
    monkeypatch.setattr(fs_acl, "_lib", lib)
    assert fs_acl.has_extended_acl(3) is expected
    assert lib.freed == [0x1000]  # always released
