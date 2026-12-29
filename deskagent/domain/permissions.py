"""What each agent may do. Anything not listed is refused."""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

from deskagent.contracts import Agent


class Operation(StrEnum):
    READ_REFERENCE = "read_reference"
    READ_INCIDENTS = "read_incidents"
    READ_TICKETS = "read_tickets"
    READ_PERSONAL = "read_personal"
    READ_CALL_STATUS = "read_call_status"
    CHECK_RECORD = "check_record"  # may this caller use it? Says nothing about why not
    VERIFY = "verify"
    START_CALL = "start_call"
    SPEAK = "speak"
    RECORD_ANSWERS = "record_answers"  # the facts, and the caller's yes or no
    RECORD_VERDICT = "record_verdict"
    ADD_NOTE = "add_note"
    CREATE_TICKET = "create_ticket"
    OPEN_INCIDENT = "open_incident"
    ADD_REPORT = "add_report"
    HAND_OFF = "hand_off"


_ALLOWED: Mapping[Agent, frozenset[Operation]] = MappingProxyType(
    {
        Agent.CONVERSATION: frozenset(
            {Operation.READ_REFERENCE, Operation.CHECK_RECORD, Operation.SPEAK}
        ),
        Agent.IDENTITY: frozenset(
            {
                Operation.READ_REFERENCE,
                Operation.READ_CALL_STATUS,
                Operation.CHECK_RECORD,
                Operation.VERIFY,
            }
        ),
        Agent.TRIAGE: frozenset(
            {
                Operation.READ_REFERENCE,
                Operation.READ_INCIDENTS,
                Operation.READ_TICKETS,
                Operation.READ_PERSONAL,
            }
        ),
        Agent.TICKET: frozenset(
            {
                Operation.READ_REFERENCE,
                Operation.READ_INCIDENTS,
                Operation.READ_TICKETS,
                Operation.ADD_NOTE,
                Operation.CREATE_TICKET,
                Operation.OPEN_INCIDENT,
                Operation.ADD_REPORT,
                Operation.HAND_OFF,
            }
        ),
        Agent.CRITIC: frozenset(
            {
                Operation.READ_REFERENCE,
                Operation.READ_INCIDENTS,
                Operation.READ_TICKETS,
                Operation.READ_PERSONAL,
                Operation.READ_CALL_STATUS,  # who is verified
                Operation.RECORD_VERDICT,
            }
        ),
        Agent.ORCHESTRATOR: frozenset(
            {
                # Public records, read back to quote what decided a call.
                Operation.READ_REFERENCE,
                Operation.READ_INCIDENTS,
                Operation.READ_CALL_STATUS,
                Operation.START_CALL,
                Operation.SPEAK,
                Operation.RECORD_ANSWERS,
                Operation.HAND_OFF,
            }
        ),
    }
)


def may(agent: Agent, operation: Operation) -> bool:
    return operation in _ALLOWED.get(agent, frozenset())
