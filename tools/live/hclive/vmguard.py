"""The harness's own check that the machine it is about to change is a live-harness VM (the same three facts
`hc run --harness-confirm` checks in hc.cli.harness_vm, read through the Env). Setup steps quit apps, close
browser windows and delete test notes, so nothing touches the machine before this passes. hc re-checks on its
own side; this is not the gate, only the harness refusing to run on the human's Mac."""

from dataclasses import dataclass

from hclive.env import Env

MARKER = "/var/db/handcuffs-harness-vm"  # equal to hc.cli.harness_vm.MARKER (a test keeps them equal)
MARKER_TEXT = "handcuffs live harness vm"


@dataclass(frozen=True, slots=True)
class Verdict:
    ok: bool
    why: str


def check(env: Env) -> Verdict:
    hv = env.run(["/usr/sbin/sysctl", "-n", "kern.hv_vmm_present"], timeout=10)
    if not hv.ok or hv.text() != "1":
        return Verdict(False, "not a VM: kern.hv_vmm_present is not 1 (refusing to touch this machine)")
    parent = env.run(["/usr/bin/stat", "-f", "%u %Lp %HT", MARKER.rsplit("/", 1)[0]], timeout=10)
    pp = parent.text().split(" ", 2) if parent.ok else []
    if len(pp) != 3 or pp[0] != "0" or pp[2] != "Directory" or not _closed(pp[1]):
        return Verdict(False, "the marker's folder must be a root-owned directory, not group/other writable")
    st = env.run(
        ["/usr/bin/stat", "-f", "%u %Lp %HT", MARKER], timeout=10
    )  # no -L: a link is "Symbolic Link"
    if not st.ok:
        return Verdict(False, f"no harness marker at {MARKER} (docs/live/vm-setup.md)")
    parts = st.text().split(" ", 2)
    if len(parts) != 3 or parts[0] != "0" or parts[2] != "Regular File" or not _closed(parts[1]):
        return Verdict(False, f"{MARKER} must be a regular file owned by root, not group/other writable")
    body = env.run(["/bin/cat", MARKER], timeout=10)
    if not body.ok or body.stdout != (MARKER_TEXT + "\n").encode():
        return Verdict(False, f"{MARKER} doesn't hold the harness marker text")
    return Verdict(True, "harness VM")


def _closed(mode: str) -> bool:
    try:
        bits = int(mode, 8)
    except ValueError:
        return False
    return not bits & 0o022
