"""Peer credentials: the connecting process must run as our uid (defence in depth behind the 0700 dir).

macOS: getsockopt(SOL_LOCAL=0, LOCAL_PEERCRED) returns a struct xucred {u_int cr_version; uid_t cr_uid; ...}
(unix(4), sys/ucred.h; XUCRED_VERSION is 0). Linux: SO_PEERCRED returns struct ucred {pid, uid, gid}.
Anything unexpected returns None, and the server closes the connection.
"""

import socket
import struct
import sys
from typing import Any

SOL_LOCAL = 0
XUCRED_VERSION = 0
_XUCRED_HEAD = struct.Struct("=II")  # cr_version, cr_uid
_XUCRED_SIZE = 76


def peer_uid(sock: Any) -> int | None:
    try:
        if sys.platform == "darwin":
            buf = sock.getsockopt(SOL_LOCAL, socket.LOCAL_PEERCRED, _XUCRED_SIZE)
            if not isinstance(buf, bytes) or len(buf) < _XUCRED_HEAD.size + 4:
                return None
            version, uid = _XUCRED_HEAD.unpack_from(buf)
            return int(uid) if version == XUCRED_VERSION else None
        option = getattr(socket, "SO_PEERCRED", None)
        if option is None:
            return None
        buf = sock.getsockopt(socket.SOL_SOCKET, option, struct.calcsize("3i"))
        _pid, uid, _gid = struct.unpack("3i", buf)
        return int(uid)
    except OSError, struct.error, TypeError, ValueError:
        return None
