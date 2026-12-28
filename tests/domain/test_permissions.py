import pytest

from deskagent.contracts import Agent
from deskagent.domain.permissions import Operation, may

WRITES = [
    Operation.ADD_NOTE,
    Operation.CREATE_TICKET,
    Operation.OPEN_INCIDENT,
    Operation.ADD_REPORT,
]


def allowed(operation: Operation) -> set[Agent]:
    return {agent for agent in Agent if may(agent, operation)}


@pytest.mark.parametrize("operation", WRITES)
def test_only_ticket_may_write(operation: Operation) -> None:
    assert allowed(operation) == {Agent.TICKET}


def test_only_identity_may_send_a_push() -> None:
    assert allowed(Operation.VERIFY) == {Agent.IDENTITY}


def test_ticket_and_the_orchestrator_may_hand_off() -> None:
    assert allowed(Operation.HAND_OFF) == {Agent.TICKET, Agent.ORCHESTRATOR}


def test_only_the_critic_may_approve_a_write() -> None:
    assert allowed(Operation.RECORD_VERDICT) == {Agent.CRITIC}


def test_only_the_orchestrator_records_facts_and_answers() -> None:
    assert allowed(Operation.RECORD_ANSWERS) == {Agent.ORCHESTRATOR}


@pytest.mark.parametrize("operation", [Operation.READ_TICKETS, Operation.READ_PERSONAL])
def test_conversation_reads_nothing_private(operation: Operation) -> None:
    assert Agent.CONVERSATION not in allowed(operation)


def test_critic_may_only_read_and_give_its_verdict() -> None:
    assert {operation for operation in Operation if may(Agent.CRITIC, operation)} == {
        Operation.READ_REFERENCE,
        Operation.READ_INCIDENTS,
        Operation.READ_TICKETS,
        Operation.READ_PERSONAL,
        Operation.READ_CALL_STATUS,
        Operation.RECORD_VERDICT,
    }


@pytest.mark.parametrize("operation", list(Operation))
def test_every_operation_is_some_agents_job(operation: Operation) -> None:
    assert allowed(operation)
