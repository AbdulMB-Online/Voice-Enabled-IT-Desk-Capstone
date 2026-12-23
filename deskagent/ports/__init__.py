"""The interfaces agents use for everything outside the app. Adapters implement them."""

from deskagent.ports.caller import (
    CallerChannel,
    CallQueue,
)
from deskagent.ports.catalog import CatalogReader
from deskagent.ports.clock import Clock
from deskagent.ports.directory import DirectoryReader
from deskagent.ports.errors import (
    ActionNotPermitted,
    AttemptLimitReached,
    CallerNotVerified,
    CallNotActive,
    IdentityUnavailable,
    InvalidRequest,
    ModelRefused,
    ModelUnavailable,
    NotAuthorized,
    NotFound,
    PortError,
    ReplyDidNotFit,
    ServiceUnreachable,
    WriteOutcomeUnknown,
)
from deskagent.ports.handoffs import HandoffWriter
from deskagent.ports.identity import IdentityVerifier
from deskagent.ports.incidents import (
    IncidentReader,
    IncidentWriter,
)
from deskagent.ports.knowledge import KnowledgeReader
from deskagent.ports.llm import LLMPort
from deskagent.ports.personal import PersonalRecordsReader
from deskagent.ports.policy import PolicyReader
from deskagent.ports.service import ServicePorts
from deskagent.ports.tickets import (
    TicketReader,
    TicketWriter,
)

__all__ = [
    "ActionNotPermitted",
    "AttemptLimitReached",
    "CallNotActive",
    "CallQueue",
    "CallerChannel",
    "CallerNotVerified",
    "CatalogReader",
    "Clock",
    "DirectoryReader",
    "HandoffWriter",
    "IdentityUnavailable",
    "IdentityVerifier",
    "IncidentReader",
    "IncidentWriter",
    "InvalidRequest",
    "KnowledgeReader",
    "LLMPort",
    "ModelRefused",
    "ModelUnavailable",
    "NotAuthorized",
    "NotFound",
    "PersonalRecordsReader",
    "PolicyReader",
    "PortError",
    "ReplyDidNotFit",
    "ServicePorts",
    "ServiceUnreachable",
    "TicketReader",
    "TicketWriter",
    "WriteOutcomeUnknown",
]
