"""The agents of one call, and what they are made from."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from deskagent.contracts import Agent, CallId, Count
from deskagent.policy.book import PolicyBook
from deskagent.ports import (
    AgentPorts,
    ConversationAgent,
    CriticAgent,
    IdentityAgent,
    TicketAgent,
    TriageAgent,
)


@dataclass(frozen=True)
class CallAgents:
    conversation: ConversationAgent
    identity: IdentityAgent
    triage: TriageAgent
    ticket: TicketAgent
    critic: CriticAgent


@dataclass(frozen=True)
class CallSetup:
    """What the agents of one call are made from."""

    call_id: CallId
    ports_for: Callable[[Agent], AgentPorts]
    book: PolicyBook
    tries_per_detail: Count


class AgentTeam(Protocol):
    """Makes the agents for each call, and says which are only standing in."""

    @property
    def stand_ins(self) -> frozenset[Agent]: ...

    def for_call(self, setup: CallSetup) -> CallAgents: ...
