"""F159: the menu-bar app that carries the bundled interpreter is the brain's host, not an interpreter app."""

import os
from pathlib import Path

from hc.cli import host
from hc.core.proc_path import ProcInfo

APP = "/Applications/handcuffs.app"
BUNDLED = APP + "/Contents/Resources/brain/python/bin/python3.14"
MENU_BAR = APP + "/Contents/MacOS/HCMenuBar"
PYTHON_APP = "/Library/Frameworks/Python.framework/Versions/3.14/Resources/Python.app"
PLISTS = {APP: "dev.handcuffs.app", PYTHON_APP: "org.python.python"}


def plist(path: Path) -> str | None:
    return PLISTS.get(str(path))


def test_an_app_carrying_the_interpreter_elsewhere_is_not_an_interpreter_app() -> None:
    assert host.interpreter_bundles(path=lambda _: BUNDLED, plist=plist) == frozenset({"org.python.python"})


def test_python_app_whose_executable_is_the_interpreter_still_is() -> None:
    own = PYTHON_APP + "/Contents/MacOS/Python"
    assert host.interpreter_bundles(path=lambda _: own, plist=plist) == frozenset({"org.python.python"})
    PLISTS[PYTHON_APP] = "org.python.custom"
    try:
        got = host.interpreter_bundles(path=lambda _: own, plist=plist)
    finally:
        PLISTS[PYTHON_APP] = "org.python.python"
    assert got == frozenset({"org.python.python", "org.python.custom"})


def test_the_bundled_brain_under_its_menu_bar_app_has_that_app_as_host() -> None:
    me, app = os.getpid(), 4242
    paths = {me: BUNDLED, app: MENU_BAR}
    procs = {app: ProcInfo(ppid=1, start_sec=100, start_usec=0)}
    got = host.host_lookup(app, proc=procs.get, path=paths.get, plist=plist)
    assert got == host.HostLookup(frozenset({"dev.handcuffs.app"}), "ok")
