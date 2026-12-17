"""A profile's stored labels as the gate's `Labels` for one agent (F108). Labels gate what an agent may do
at all; they never remove a confirmation (always-confirm and the name floor still apply, tested)."""

from hc.agents.profile import Profile
from hc.core.refs import AgentRef
from hc.safety.labels import Labels


def labels_for(profile: Profile, agent: AgentRef) -> Labels:
    """The labels of `profile`, bound to `agent`, which must be that profile's agent."""
    if type(agent) is not AgentRef or agent.id != profile.id:
        raise ValueError("labels_for: the profile belongs to another agent")
    stored = profile.labels
    return Labels(
        agent=agent, reads=stored.reads, types=stored.types, sends=stored.sends, spends=stored.spends
    )
