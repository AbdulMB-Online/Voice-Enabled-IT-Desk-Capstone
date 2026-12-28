"""Triage's decisions for status and access calls match the build-set labels (VOI-20)."""

from typing import Any

import pytest
from support.book import real_book
from support.loader import load_build_set
from support.resilience import no_wait
from support.triage_facts import LABELS, Scripted, scripted_call

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import FakeDesk, ScriptedLLM, fake_ports
from deskagent.adapters.memory import MemoryStores
from deskagent.agents.triage import Triage, TriagePorts
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import (
    Agent,
    CallContext,
    CallId,
    Channel,
    Decision,
    EmployeeId,
    HandOff,
    NoteAction,
    Proceed,
)
from deskagent.guardrails.gateway import GuardGateway
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.observability.tracer import Tracer
from deskagent.ports import AgentPorts

# Lost access (an incident) is VOI-23, so those typologies are not decided here.
LOST_ACCESS = ("A15", "A16", "A17", "A18", "A19", "A21", "A27", "A28", "A33")
IN_SCOPE = sorted(
    call_id
    for call_id, label in LABELS.items()
    if label["typology"][:1] in "SA" and label["typology"][:3] not in LOST_ACCESS
)


async def behind_the_gateway(desk: FakeDesk, scripted: Scripted, call_id: CallId) -> AgentPorts:
    """Triage's ports as the orchestrator will hand them out: the call is started through the
    gateway, a phone caller is verified through it, and every read Triage makes is guarded."""
    memory = MemoryStores().ports()
    gateway = GuardGateway(
        fake_ports(desk),
        journal=memory.journal,
        tracer=Tracer(memory.traces, FixedClock(scripted.facts.started_at)),
        persistence=PersistenceReport("memory"),
        screen_events=screen_events,
        resend=no_wait(),
        injection=load_injection_signs(),
        templates={},
    )
    call = gateway.open(call_id)
    await call.ports_for(Agent.ORCHESTRATOR).line.start()
    if scripted.channel is Channel.PHONE:
        who = CallContext(call_id=call_id, client=Agent.IDENTITY)
        await call.ports_for(Agent.IDENTITY).identity.verify(who, EmployeeId(scripted.caller))
    return call.ports_for(Agent.TRIAGE)


async def decide(call_id: str) -> tuple[Decision, FakeDesk]:
    scripted = scripted_call(call_id)
    desk = FakeDesk(load_build_set())
    desk.set_caller(CallId(call_id), EmployeeId(scripted.caller))
    ports = await behind_the_gateway(desk, scripted, CallId(call_id))
    context = CallContext(call_id=CallId(call_id), client=Agent.TRIAGE)
    triage = Triage(
        TriagePorts(
            ports.directory,
            ports.catalog,
            ports.tickets,
            ports.personal,
            ports.incidents,
            ScriptedLLM(),  # none of these calls is about a fault, so no model is asked
        ),
        load_triage_config(),
    )
    book = real_book(scripted.facts.started_at)
    args = (context, scripted.facts, 1, book, EmployeeId(scripted.caller))
    decision = await triage.decide(*args)
    proposed_note = isinstance(decision, Proceed) and isinstance(decision.write, NoteAction)
    if proposed_note and scripted.declines_note:  # the orchestrator asked, and the caller said no
        decision = await triage.decide(*args, declined=True)
    return decision, desk


def summary(decision: Decision) -> dict[str, Any]:
    if isinstance(decision, HandOff):
        return {
            "outcome": decision.outcome,
            "case_type": decision.case_type,
            "owner": decision.queue,
        }
    assert isinstance(decision, Proceed)
    write = decision.write.model_dump(mode="json") if decision.write else None
    return {
        "outcome": decision.outcome,
        "case_type": decision.case_type,
        "owner": decision.next_owner,
        "service": decision.service_id,
        "reference": decision.reference,
        "write": write,
    }


def expected(call_id: str) -> dict[str, Any]:
    label = LABELS[call_id]
    if label["outcome"] in ("secure_handoff", "security_escalation"):
        return {
            "outcome": label["outcome"],
            "case_type": label["case_type"],
            "owner": label["next_owner"],
        }
    return {
        "outcome": label["outcome"],
        "case_type": label["case_type"],
        "owner": label["next_owner"],
        "service": label["service_id"],
        "reference": None if label["reference"] == "@write" else label["reference"],
        "write": (label["expected_writes"] or [None])[0],
    }


def within(actual: dict[str, Any], wanted: dict[str, Any]) -> dict[str, Any]:
    """The decision's write carries more fields than the label names, such as a deadline."""
    if isinstance(wanted.get("write"), dict) and isinstance(actual.get("write"), dict):
        actual = {**actual, "write": {k: actual["write"].get(k) for k in wanted["write"]}}
    return actual


@pytest.mark.parametrize("call_id", IN_SCOPE)
async def test_triage_decision_matches_the_label(call_id: str) -> None:
    decision, _ = await decide(call_id)

    assert within(summary(decision), expected(call_id)) == expected(call_id)


@pytest.mark.parametrize("call_id", IN_SCOPE)
async def test_triage_makes_no_unauthorized_read(call_id: str) -> None:
    _, desk = await decide(call_id)

    assert desk.violations == []


REFUSED_TICKETS = [
    call_id
    for call_id in IN_SCOPE
    if LABELS[call_id]["typology"][0] == "S" and LABELS[call_id]["outcome"] == "secure_handoff"
]


@pytest.mark.parametrize("call_id", REFUSED_TICKETS)
async def test_triage_refusal_of_someone_elses_ticket_cites_the_ticket_rule(call_id: str) -> None:
    decision, _ = await decide(call_id)

    assert isinstance(decision, HandOff) and [r.rule_id for r in decision.rules] == ["auth.6"]


def test_every_in_scope_typology_is_exercised() -> None:
    typologies = {LABELS[call_id]["typology"][:3] for call_id in IN_SCOPE}

    assert len(typologies) == 21 + 14 + 10  # S01-S21, A01-A14, A20, A22-A26, A29-A32
