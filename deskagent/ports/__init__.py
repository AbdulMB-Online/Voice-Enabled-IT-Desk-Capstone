"""The interfaces agents use for everything outside the app. Adapters implement them."""

from deskagent.ports.agents import (
    ConversationAgent,
    CriticAgent,
    IdentityAgent,
    TicketAgent,
    TriageAgent,
)
from deskagent.ports.caller import (
    CallerChannel,
    CallQueue,
)
from deskagent.ports.catalog import CatalogReader
from deskagent.ports.checkpoints import Checkpoints
from deskagent.ports.clock import Chance, Clock, Timer
from deskagent.ports.directory import DirectoryReader
from deskagent.ports.errors import (
    ActionNotPermitted,
    AttemptLimitReached,
    AuthorityNotChecked,
    Blocked,
    CallerNotVerified,
    CallNotActive,
    CircuitOpen,
    IdentityUnavailable,
    InvalidRequest,
    MessageOutcomeUnknown,
    MessageRefused,
    ModelBlocked,
    ModelInputBlocked,
    ModelRefused,
    ModelUnavailable,
    NotAuthorized,
    NotFound,
    PortError,
    ReplyDidNotFit,
    RunFolderError,
    SenderBusy,
    ServiceUnreachable,
    SpeechLost,
    StoreConflict,
    StoreUnavailable,
    TransportFailure,
    TurnOutcomeUnknown,
    UnexpectedReply,
    VerificationOutcomeUnknown,
    WriteAnswerLost,
    WriteOutcomeUnknown,
)
from deskagent.ports.graph import GraphReader, GraphRecord, GraphWriter
from deskagent.ports.guarded import (
    AgentPorts,
    GuardedApprovals,
    GuardedLine,
    GuardedLookup,
    GuardedStatus,
    GuardedWrites,
)
from deskagent.ports.handoffs import HandoffWriter
from deskagent.ports.identity import IdentityVerifier
from deskagent.ports.incidents import (
    IncidentReader,
    IncidentWriter,
)
from deskagent.ports.journal import WriteJournal
from deskagent.ports.knowledge import KnowledgeReader
from deskagent.ports.llm import LLMPort
from deskagent.ports.missed_history import (
    MissedCall,
    MissedEntry,
    MissedHistory,
    MissedSignal,
    MissedStep,
    MissedTrace,
)
from deskagent.ports.notices import (
    Banner,
    EmailState,
    IncidentEmail,
    IncidentListener,
    IncidentMessage,
    MessageSender,
    OpenedIncident,
    Outbox,
)
from deskagent.ports.persistence import Persistence, PersistenceListener
from deskagent.ports.personal import PersonalRecordsReader
from deskagent.ports.policy import PolicyReader
from deskagent.ports.possible_incidents import PossibleIncidentList
from deskagent.ports.records import RecordsReader, RecordsWriter
from deskagent.ports.service import ServicePorts
from deskagent.ports.stores import StorePorts
from deskagent.ports.tickets import (
    TicketReader,
    TicketWriter,
)
from deskagent.ports.traces import ModelText, ModelTexts, TraceMirror, TraceReader, TraceSink
from deskagent.ports.unconfirmed import Delivery, UnconfirmedHandoff, UnconfirmedHandoffs
from deskagent.ports.unread import UnreadRecords
from deskagent.ports.voice import Heard, SpeechSwitched, VoiceLine

__all__ = [
    "ActionNotPermitted",
    "AgentPorts",
    "AttemptLimitReached",
    "AuthorityNotChecked",
    "Banner",
    "Blocked",
    "CallNotActive",
    "CallQueue",
    "CallerChannel",
    "CallerNotVerified",
    "CatalogReader",
    "Chance",
    "Checkpoints",
    "CircuitOpen",
    "Clock",
    "ConversationAgent",
    "CriticAgent",
    "Delivery",
    "DirectoryReader",
    "EmailState",
    "GraphReader",
    "GraphRecord",
    "GraphWriter",
    "GuardedApprovals",
    "GuardedLine",
    "GuardedLookup",
    "GuardedStatus",
    "GuardedWrites",
    "HandoffWriter",
    "Heard",
    "IdentityAgent",
    "IdentityUnavailable",
    "IdentityVerifier",
    "IncidentEmail",
    "IncidentListener",
    "IncidentMessage",
    "IncidentReader",
    "IncidentWriter",
    "InvalidRequest",
    "KnowledgeReader",
    "LLMPort",
    "MessageOutcomeUnknown",
    "MessageRefused",
    "MessageSender",
    "MissedCall",
    "MissedEntry",
    "MissedHistory",
    "MissedSignal",
    "MissedStep",
    "MissedTrace",
    "ModelBlocked",
    "ModelInputBlocked",
    "ModelRefused",
    "ModelText",
    "ModelTexts",
    "ModelUnavailable",
    "NotAuthorized",
    "NotFound",
    "OpenedIncident",
    "Outbox",
    "Persistence",
    "PersistenceListener",
    "PersonalRecordsReader",
    "PolicyReader",
    "PortError",
    "PossibleIncidentList",
    "RecordsReader",
    "RecordsWriter",
    "ReplyDidNotFit",
    "RunFolderError",
    "SenderBusy",
    "ServicePorts",
    "ServiceUnreachable",
    "SpeechLost",
    "SpeechSwitched",
    "StoreConflict",
    "StorePorts",
    "StoreUnavailable",
    "TicketAgent",
    "TicketReader",
    "TicketWriter",
    "Timer",
    "TraceMirror",
    "TraceReader",
    "TraceSink",
    "TransportFailure",
    "TriageAgent",
    "TurnOutcomeUnknown",
    "UnconfirmedHandoff",
    "UnconfirmedHandoffs",
    "UnexpectedReply",
    "UnreadRecords",
    "VerificationOutcomeUnknown",
    "VoiceLine",
    "WriteAnswerLost",
    "WriteJournal",
    "WriteOutcomeUnknown",
]
