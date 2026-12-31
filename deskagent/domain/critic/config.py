"""The values the Critic's checks depend on. They live in files, never in the logic."""

from collections.abc import Mapping
from dataclasses import dataclass

from deskagent.contracts import GroupId
from deskagent.domain.critic.case import WriteCase


@dataclass(frozen=True)
class CriticConfig:
    # Shared with Triage, so both read the service's own words alike.
    open_states: frozenset[str]
    no_decision_markers: frozenset[str]
    owner_decision_markers: frozenset[str]
    job_markers: frozenset[str]
    access_group: GroupId
    # The Critic's own.
    identity_group: GroupId  # takes access lost with no decision by the owner
    desk_group: GroupId  # takes a problem resolved on the call
    sections: Mapping[WriteCase, tuple[str, ...]]  # the rule IDs that can apply to each write
