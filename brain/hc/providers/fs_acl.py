"""Does an open file or folder carry an extended ACL? (F088 security review, macOS only.)

Mode bits alone don't say who may write: `chmod +a "everyone allow write"` grants write through an ACL
while the mode stays 0600. The routing file and its folder are refused when either has any ACL entry.

libSystem calls (man acl_get_fd_np, acl_get_entry, acl_free; macOS 27.2 SDK <sys/acl.h>, checked
2026-12-17): `acl_get_fd_np(fd, ACL_TYPE_EXTENDED)` returns NULL with errno ENOENT when there is no ACL;
`acl_get_entry(acl, ACL_FIRST_ENTRY, &entry)` returns 0 when the ACL has an entry, and -1 with errno EINVAL
when it has none; any other result or errno means it can't tell, so the caller refuses (None; F088
security note, fixed in F090). `acl_free` releases the ACL.
Stdlib `ctypes` (https://docs.python.org/3.14/library/ctypes.html) is allowed in this one module only
(tests/guardrails/imports.py `CTYPES_ALLOWED`).
"""

import ctypes
import errno

__all__ = ["has_extended_acl"]

ACL_TYPE_EXTENDED = 0x00000100
ACL_FIRST_ENTRY = 0
_LIBSYSTEM = "/usr/lib/libSystem.B.dylib"
_NO_ACL = frozenset({errno.ENOENT, errno.EOPNOTSUPP, errno.ENOTSUP})
_lib: ctypes.CDLL | None = None


def _libsystem() -> ctypes.CDLL:
    global _lib
    if _lib is None:
        lib = ctypes.CDLL(_LIBSYSTEM, use_errno=True)
        lib.acl_get_fd_np.restype = ctypes.c_void_p
        lib.acl_get_fd_np.argtypes = [ctypes.c_int, ctypes.c_int]
        lib.acl_get_entry.restype = ctypes.c_int
        lib.acl_get_entry.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
        lib.acl_free.restype = ctypes.c_int
        lib.acl_free.argtypes = [ctypes.c_void_p]
        _lib = lib
    return _lib


def has_extended_acl(fd: int) -> bool | None:
    """True if the descriptor's file has at least one ACL entry, False if none, None if it can't tell."""
    try:
        lib = _libsystem()
    except OSError:
        return None
    ctypes.set_errno(0)
    acl = lib.acl_get_fd_np(fd, ACL_TYPE_EXTENDED)
    if not acl:
        return False if ctypes.get_errno() in _NO_ACL else None
    try:
        entry = ctypes.c_void_p()
        ctypes.set_errno(0)
        result = lib.acl_get_entry(acl, ACL_FIRST_ENTRY, ctypes.byref(entry))
        failure = ctypes.get_errno()  # read before acl_free, which may change errno
    finally:
        lib.acl_free(acl)
    if result == 0:
        return True
    if result == -1 and failure == errno.EINVAL:
        return False
    return None
