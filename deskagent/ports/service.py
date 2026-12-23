"""Every port the service backs, so the composition root can swap them together."""

from dataclasses import dataclass

from deskagent.ports.caller import CallerChannel, CallQueue
from deskagent.ports.catalog import CatalogReader
from deskagent.ports.directory import DirectoryReader
from deskagent.ports.handoffs import HandoffWriter
from deskagent.ports.identity import IdentityVerifier
from deskagent.ports.incidents import IncidentReader, IncidentWriter
from deskagent.ports.knowledge import KnowledgeReader
from deskagent.ports.personal import PersonalRecordsReader
from deskagent.ports.policy import PolicyReader
from deskagent.ports.tickets import TicketReader, TicketWriter


@dataclass(frozen=True)
class ServicePorts:
    directory: DirectoryReader
    catalog: CatalogReader
    knowledge: KnowledgeReader
    policy: PolicyReader
    identity: IdentityVerifier
    tickets: TicketReader
    ticket_writes: TicketWriter
    personal: PersonalRecordsReader
    incidents: IncidentReader
    incident_writes: IncidentWriter
    handoffs: HandoffWriter
    caller: CallerChannel
    queue: CallQueue
