"""The agent profile (plan.md 4.6, F108): plain frozen values. `schema.parse_profile` is the only way a
profile is checked; `store.save` re-parses before writing, so nothing unchecked reaches disk.

`personality` is read only inside hc.agents (guardrail tests/guardrails/test_persona_free.py).
`planner_view` is the one profile-to-planner conversion and carries the specialty prompt only (spec B-20).
"""

from dataclasses import dataclass, field

from hc.core.ids import AgentId


@dataclass(frozen=True, slots=True, kw_only=True)
class ProfileLabels:
    """Permission labels as stored. Defaults (a profile file that omits `labels`) stay the F108 proposal:
    Reads and Types on, Sends and Spends off; the built-in profile has all four on (F188, hc.agents.builtin).
    What a new agent starts with is F109's (backlog). `safety.Labels` keeps its own all-off default."""

    reads: bool = True
    types: bool = True
    sends: bool = False
    spends: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelRef:
    """Which provider and model a job uses, and the NAME of its key (never the key, never a host)."""

    provider: str
    model: str | None = None
    key_env: str | None = None
    key_keychain: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Models:
    """None for a job: routing.toml decides."""

    planner: ModelRef | None = None
    decisions: ModelRef | None = None
    stt: ModelRef | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Profile:
    id: AgentId
    name: str
    avatar: str
    colour: str
    voice: str | None
    personality: str = field(repr=False)  # never in a repr (F108 security review)
    specialty_prompt: str
    allowed_apps: tuple[str, ...]
    labels: ProfileLabels = field(default_factory=ProfileLabels)
    models: Models = field(default_factory=Models)
    notes: str = field(default="", repr=False)
    ask_before_bring_forward: bool = False  # F053 (schema 3): ask before bringing apps forward; Q11: off


@dataclass(frozen=True, slots=True)
class PlannerView:
    """Everything of a profile the planner prompt may see: the task guidance only."""

    specialty: str


def planner_view(profile: Profile) -> PlannerView:
    return PlannerView(specialty=profile.specialty_prompt)
