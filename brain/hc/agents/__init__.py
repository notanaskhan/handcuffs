"""Agent profiles (plan.md 4.6, F108): format, validation, schema migration and storage. Imports only
stdlib and hc.core (plan 2.1). `personality` is read only in this package; the planner gets
`planner_view(profile)`, which carries the specialty prompt only (spec B-20)."""

from hc.agents.builtin import CLI_PROFILE
from hc.agents.errors import ProfileError
from hc.agents.jsonio import loads
from hc.agents.migrate import SCHEMA_VERSION
from hc.agents.profile import ModelRef, Models, PlannerView, Profile, ProfileLabels, planner_view
from hc.agents.schema import parse_profile, to_dict, to_json
from hc.agents.store import ProfileStore

__all__ = [
    "CLI_PROFILE",
    "SCHEMA_VERSION",
    "ModelRef",
    "Models",
    "PlannerView",
    "Profile",
    "ProfileError",
    "ProfileLabels",
    "ProfileStore",
    "loads",
    "parse_profile",
    "planner_view",
    "to_dict",
    "to_json",
]
