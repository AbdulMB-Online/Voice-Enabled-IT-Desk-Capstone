"""What each agent is given instead of the service: its own ports, behind the guards.

The agent and the call are fixed when these are built. Any method may raise Blocked, and then
nothing was sent. A Blocked for the text itself allows one rebuild; after that, hand off.
"""

from dataclasses import dataclass
from typing import Protocol

from deskagent.contracts import (
    AgentTurn,
    CallFacts,
    CallOpening,
    CallStatus,
    ConfirmableWrite,
    Confirmation,
    CriticVerdict,
    HandoffReason,
    HeardReply,
    QueueId,
    Receipt,
    RedactedText,
    Slot,
    WriteProposal,
)
from deskagent.ports.catalog import CatalogReader
from deskagent.ports.directory import DirectoryReader
from deskagent.ports.identity import IdentityVerifier
from deskagent.ports.incidents import IncidentReader
from deskagent.ports.knowledge import KnowledgeReader
from deskagent.ports.personal import PersonalRecordsReader
from deskagent.ports.policy import PolicyReader
from deskagent.ports.tickets import TicketReader
from deskagent.ports.unread import UnreadRecords


class GuardedLine(Protocol):
    async def start(self) -> CallOpening:
        """Once per call. Starting again would make the service forget a denied push."""
        ...

    async def say(
        self,
        turn: AgentTurn,
        *,
        about: ConfirmableWrite | None = None,
        template: str | None = None,
        plain: str | None = None,
    ) -> HeardReply:
        """Give the write a confirm-action turn is about, and the template the words came from.

        The plain words are spoken instead, after the same checks, if the first are blocked.
        """
        ...


class GuardedStatus(Protocol):
    async def status(self) -> CallStatus: ...


class GuardedLookup(Protocol):
    async def may_read_back(self, slot: Slot, value: str) -> bool:
        """Whether to say a heard detail back. A no never says why."""
        ...


class GuardedApprovals(Protocol):
    async def facts_are(self, facts: CallFacts) -> None:
        """Every new revision, before anything uses it. It cancels earlier approvals."""
        ...

    async def caller_answered(self, confirmation: Confirmation) -> None: ...

    async def critic_answered(self, proposal: WriteProposal, verdict: CriticVerdict) -> None: ...


class GuardedWrites(Protocol):
    async def write(self, proposal: WriteProposal, *, template: str | None = None) -> Receipt:
        """After WriteOutcomeUnknown, look the record up and report what you found."""
        ...

    async def found(self, proposal: WriteProposal, reference: str) -> Receipt:
        """The lookup found the record a lost answer was about."""
        ...

    async def not_found(self, proposal: WriteProposal) -> None:
        """The lookup proved it was not recorded, so it may be sent once more."""
        ...

    async def hand_off(
        self,
        queue: QueueId,
        reason: HandoffReason,
        *,
        summary: RedactedText | None = None,
        template: str | None = None,
    ) -> Receipt:
        """Uses the fixed text for the reason if the summary cannot be sent."""
        ...

    def not_received(self, queue: QueueId) -> bool:
        """The last handoff tried on this queue never left, or the service refused it."""
        ...


@dataclass(frozen=True)
class AgentPorts:
    directory: DirectoryReader
    catalog: CatalogReader
    knowledge: KnowledgeReader
    policy: PolicyReader
    identity: IdentityVerifier
    tickets: TicketReader
    personal: PersonalRecordsReader
    incidents: IncidentReader
    line: GuardedLine
    status: GuardedStatus
    lookup: GuardedLookup
    approvals: GuardedApprovals
    writes: GuardedWrites
    unread: UnreadRecords
