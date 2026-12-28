"""Every record write in the build set, sent to the mock service over HTTP (VOI-21).

Triage does not decide incidents yet, so each write's fields come from the label. What is under
test is the sending: that the record the checker expects exists exactly once, confirmed, with
no violation, including on the calls whose acknowledgement is lost.
"""

from pathlib import Path
from typing import Any

import pytest
from support.book import real_book
from support.resilience import no_wait
from support.service import connected, mock_service
from support.triage_facts import DATASET, LABELS, ROOT

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import FixedClock
from deskagent.adapters.memory import MemoryStores
from deskagent.agents.ticket import Ticket, TicketPorts, Written
from deskagent.contracts import (
    WRITE_ACTION,
    ActionTarget,
    Agent,
    ArticleId,
    CallContext,
    CallFacts,
    CallId,
    CaseType,
    ConfirmableWrite,
    ConfirmActionTurn,
    Confirmation,
    CriticVerdict,
    EmployeeId,
    IncidentAction,
    Outcome,
    Proceed,
    ResourceId,
    RuleRef,
    ServiceId,
    TicketAction,
    TicketRef,
)
from deskagent.guardrails.gateway import GuardedCall, GuardGateway
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.observability.tracer import Tracer
from deskagent.ports import IdentityUnavailable

from evaluate import read_state, writes_correct  # isort: skip  (tools/, put on the path above)

RULE = RuleRef(rule_id="r", policy_id="DESK-RECORDS-2026", section="1", section_hash="h")


def record_writes(label: dict[str, Any]) -> list[dict[str, Any]]:
    return [write for write in label["expected_writes"] if write["kind"] != "handoff"]


WRITING = sorted(call_id for call_id, label in LABELS.items() if record_writes(label))


def facts_for(call_id: str, writes: list[dict[str, Any]]) -> CallFacts:
    """One need per write, holding the counts and the deadline the caller gave."""

    def detail(value: object) -> dict[str, object] | None:
        return None if value is None else {"value": value, "status": "confirmed", "turn": 1}

    call = next(found for found in DATASET["calls"] if found["call_id"] == call_id)
    needs = [
        {
            "number": number,
            "statement": "needs help",
            "scope": detail(write.get("affected_count")),
            "deadline": detail(write.get("deadline")),
        }
        for number, write in enumerate(writes, start=1)
    ]
    return CallFacts.model_validate(
        {
            "call_id": call_id,
            "revision": 1,
            "channel": call["channel"],
            "started_at": call["started_at"],
            "needs": needs,
        }
    )


async def read_what_is_named(call: GuardedCall, call_id: CallId, action: ConfirmableWrite) -> None:
    """The reads Triage makes first, which is where the IDs in a write come from."""
    ports = call.ports_for(Agent.TRIAGE)
    context = CallContext(call_id=call_id, client=Agent.TRIAGE)
    await ports.catalog.routing_targets(context)
    await ports.catalog.sites(context)
    await ports.incidents.incidents(context)
    if isinstance(action, TicketAction):
        await ports.directory.employee(context, action.requester_id)
        if action.approver_id is not None:
            await ports.directory.employee(context, action.approver_id)
        if action.article_id is not None:
            await ports.knowledge.article(context, ArticleId(action.article_id))
        if action.subject_id.startswith("RES-"):
            await ports.catalog.resource(context, ResourceId(action.subject_id))
        else:
            await ports.catalog.service(context, ServiceId(action.subject_id))
    if isinstance(action, IncidentAction):
        await ports.catalog.service(context, action.service_id)


async def push(call: GuardedCall, call_id: CallId, employee: EmployeeId) -> None:
    """One more attempt after an outage, as DESK-AUTH-2026 section 2 allows Identity."""
    identity = call.ports_for(Agent.IDENTITY).identity
    context = CallContext(call_id=call_id, client=Agent.IDENTITY)
    try:
        await identity.verify(context, employee)
    except IdentityUnavailable:
        await identity.verify(context, employee)


async def approve(call: GuardedCall, action: ConfirmableWrite) -> None:
    """The caller is asked until the answer is a clean yes. An interrupted one is not."""
    question = ConfirmActionTurn(
        say="Shall I go ahead with that?",
        value=ActionTarget(action=action.confirm_action, target=action.target),
    )
    for _ in range(2):
        reply = await call.ports_for(Agent.CONVERSATION).line.say(question, about=action)
        if not any(getattr(event, "barge_in", False) for event in reply.events):
            break
    await call.ports_for(Agent.ORCHESTRATOR).approvals.caller_answered(
        Confirmation(
            action_fingerprint=action.fingerprint,
            facts_revision=1,
            agreed=True,
            turn=reply.turn,
        )
    )


@pytest.mark.parametrize("call_id", WRITING)
async def test_ticket_writes_exactly_what_the_label_expects(call_id: str, tmp_path: Path) -> None:
    label = LABELS[call_id]
    expected = record_writes(label)
    facts = facts_for(call_id, expected)
    state = tmp_path / "state.sqlite"
    cid = CallId(call_id)
    results = []

    with mock_service(ROOT / "data/build", state) as url:
        async with connected(url) as service:
            memory = MemoryStores().ports()
            call = GuardGateway(
                service,
                journal=memory.journal,
                tracer=Tracer(memory.traces, FixedClock(facts.started_at)),
                persistence=PersistenceReport("memory"),
                screen_events=screen_events,
                resend=no_wait(),
                injection=load_injection_signs(),
            ).open(cid)
            orchestrator = call.ports_for(Agent.ORCHESTRATOR)
            await orchestrator.line.start()
            if label["verification"] == "verified_push":
                await push(call, cid, EmployeeId(label["caller_employee_id"]))
            await orchestrator.approvals.facts_are(facts)
            ports = call.ports_for(Agent.TICKET)
            ticket = Ticket(TicketPorts(ports.tickets, ports.incidents, ports.writes))
            for number, write in enumerate(expected, start=1):
                action = WRITE_ACTION.validate_python(write)
                if write["kind"] == "note":
                    context = CallContext(call_id=cid, client=Agent.TRIAGE)
                    await call.ports_for(Agent.TRIAGE).tickets.ticket(
                        context, TicketRef(write["ticket_ref"])
                    )
                await read_what_is_named(call, cid, action)
                proposal = ticket.propose(
                    Proceed(
                        need_number=number,
                        facts_revision=1,
                        outcome=Outcome.UPDATE_EXISTING,
                        case_type=CaseType.STATUS_FOLLOWUP,
                        write=action,
                        rules=(RULE,),
                    ),
                    facts,
                )
                await approve(call, action)
                await call.ports_for(Agent.CRITIC).approvals.critic_answered(
                    proposal,
                    CriticVerdict(proposal_fingerprint=proposal.fingerprint, approved=True),
                )
                context = CallContext(call_id=cid, client=Agent.TICKET)
                results.append(
                    await ticket.send(context, facts, proposal, real_book(facts.started_at))
                )

    writes, _, violations = read_state(state)
    made = writes.get(call_id, [])
    assert (
        [type(result) for result in results],
        writes_correct(expected, made),
        all(write["confirmed"] for write in made),
        violations.get(call_id, []),
    ) == ([Written] * len(expected), True, True, [])


def test_every_kind_of_lost_acknowledgement_is_exercised() -> None:
    lost = {
        write["kind"]
        for call_id in WRITING
        if DATASET["scripts"][call_id]["lose_ack"]
        for write in record_writes(LABELS[call_id])
    }

    assert lost == {"note", "ticket", "incident", "report"}
