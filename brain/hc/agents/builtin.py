"""The built-in CLI agent (F108): the Phase 1 core fields as a schema 1 profile, migrated to the current
schema (3 since F053: it never asks before bringing apps forward, Q11).

`agt_cli`, named `cli`; Reads, Types, Sends and Spends on since F188 (L15 amended; sends and spends ask once,
S-4; hc.session.session's order guard checks money taps spend before it imports);
no standing allowed apps (the run target comes from `--app`); no specialty. `session.CLI_RUN_PROFILE` is
derived from it. It is a constant: `hc run` never loads a profile from disk (F108 scope), so no file can
loosen the run's labels before Live arming (F030/F036).
"""

from typing import Any

from hc.agents.schema import parse_profile

CLI_V1: dict[str, Any] = {
    "schema": 1,
    "id": "agt_cli",
    "name": "cli",
    "allowed_apps": [],
    "labels": {"reads": True, "types": True, "sends": True, "spends": True},
    "specialty_prompt": "",
}
CLI_PROFILE = parse_profile(CLI_V1, file_id="agt_cli")
