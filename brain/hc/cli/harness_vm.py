"""`hc run --live --harness-confirm` (live harness, docs/live/README.md): the typed "go live" phrase is
replaced by an attestation that this process runs inside a live-harness macOS VM. It never arms anything
by itself: after it, the run goes through the same arm handshake (stop tap, Accessibility, secure input),
the same gate and the same confirm card (which, with no terminal, cancels) as a typed phrase.

All three must hold, each checked independently, or the run refuses before anything is spawned:
1. `HC_HARNESS_VM` is exactly "1" in the environment (the harness sets it; nothing else does).
2. The kernel says this macOS is a hypervisor's guest (`kern.hv_vmm_present` == 1, hc.core.proc_path). A
   bare-metal Mac reads 0 and no software in it can change that.
3. MARKER exists as a regular file (not a link), owned by root, not writable by group or others, in a
   directory owned by root that isn't writable by group or others, holding exactly MARKER_TEXT. Creating it
   needs an administrator (`sudo`) inside the VM; the VM setup doc (docs/live/vm-setup.md) does it once.

So the flag can't be turned on on a normal machine by an environment variable, a dotfile, a config file or a
script running as the user. Threat model (security review 2026-12-23): strictly stronger than the typed
phrase against env, dotfile or argv injection; equal to it, not stronger, against code already running as the
user (which could patch this venv, or type the phrase through a pty). Every refusal is one fixed line;
nothing read is ever printed.
"""

import os
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Final

from hc.core.proc_path import hypervisor_present

ENV_NAME: Final = "HC_HARNESS_VM"
MARKER: Final = "/var/db/handcuffs-harness-vm"
MARKER_TEXT: Final = b"handcuffs live harness vm\n"
MARKER_MAX: Final = 256

REFUSED: Final = (
    "hc: --harness-confirm works only inside a live-harness VM (docs/live/README.md). Nothing was started."
)
ACCEPTED: Final = "hc: harness VM attested: Live confirmed without the typed phrase (--harness-confirm)."


@dataclass(frozen=True, slots=True)
class Probe:
    """What the attestation reads (tests pass fakes; production reads the real machine)."""

    env: Mapping[str, str] = field(default_factory=lambda: os.environ)
    hypervisor: Callable[[], bool | None] = hypervisor_present
    marker: str = MARKER
    owner_uid: int = 0  # root; a test points it at its own uid to plant a marker in tmp_path


def _owned_closed(st: os.stat_result, uid: int) -> bool:
    return st.st_uid == uid and not st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)


def _marker_ok(path: str, uid: int) -> bool:
    try:
        parent = os.lstat(os.path.dirname(path))
        if not stat.S_ISDIR(parent.st_mode) or not _owned_closed(parent, uid):
            return False
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or not _owned_closed(st, uid) or st.st_size > MARKER_MAX:
            return False
        return os.read(fd, MARKER_MAX + 1) == MARKER_TEXT
    except OSError:
        return False
    finally:
        os.close(fd)


def attested(probe: Probe | None = None) -> bool:
    """True only when all three checks above hold. Never raises."""
    p = probe or Probe()
    try:
        if p.env.get(ENV_NAME) != "1":
            return False
        if p.hypervisor() is not True:
            return False
        return _marker_ok(p.marker, p.owner_uid)
    except Exception:
        return False
