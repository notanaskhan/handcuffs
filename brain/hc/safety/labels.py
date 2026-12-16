"""Permission labels (spec S-2, F040): what one agent may do at all, from its profile's `labels{}` (plan 4.4).

Four exact-bool flags, all off by default (fail closed). The session fills them from the profile (F030);
there is no "default all-on". A Labels value belongs to one agent: with no agent it grants nothing (it acts
exactly like no labels), and labels of another agent deny `label.unknown` in the gate stage
(hc.safety.label_stage). This module holds no gate imports, so GateContext can type-check against it.

`may_observe()` is the one check before an `observe` request is built (hc.act.observe, the only producer):
with reads off nothing is sent to the client.
"""

from dataclasses import dataclass

from hc.core.refs import AgentRef

READS, TYPES, SENDS, SPENDS, UNKNOWN = (
    "label.reads",
    "label.types",
    "label.sends",
    "label.spends",
    "label.unknown",
)
LABEL_RULES = frozenset({READS, TYPES, SENDS, SPENDS, UNKNOWN})
FLAGS = ("reads", "types", "sends", "spends")


@dataclass(frozen=True, slots=True, kw_only=True)
class Labels:
    agent: AgentRef | None = None
    reads: bool = False
    types: bool = False
    sends: bool = False
    spends: bool = False

    def __post_init__(self) -> None:
        if self.agent is not None and type(self.agent) is not AgentRef:
            raise TypeError("Labels.agent must be an AgentRef or None")
        for name in FLAGS:
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"Labels.{name} must be a bool (never an int, a string or None)")


def granted(labels: object, agent: AgentRef) -> Labels | None:
    """The labels that apply to `agent`: all off when none are set or they name no agent; None when they
    belong to another agent (the caller denies `label.unknown`)."""
    if type(labels) is not Labels or labels.agent is None:
        return Labels(agent=agent)
    return labels if labels.agent.id == agent.id else None


def may_observe(labels: object, agent: AgentRef | None = None) -> bool:
    """Whether an observe request may be sent. Reads must be on, the labels must name an agent, and when
    `agent` is given it must be that agent."""
    if type(labels) is not Labels or labels.agent is None or labels.reads is not True:
        return False
    return agent is None or (type(agent) is AgentRef and agent.id == labels.agent.id)


__all__ = ["LABEL_RULES", "Labels", "granted", "may_observe"]
