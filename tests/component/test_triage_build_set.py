"""Triage's decisions for status and access calls match the build-set labels (VOI-20)."""

import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from support.book import real_book
from support.loader import load_build_set, load_world
from support.resilience import no_wait
from support.triage_facts import DATASET, LABELS, Scripted, scripted_call
from support.unread import KeptUnread

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import FakeDesk, FakeWorld, ScriptedLLM, fake_ports
from deskagent.adapters.memory import MemoryStores
from deskagent.adapters.no_model import NoModel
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
    NeedMore,
    NoteAction,
    Proceed,
)
from deskagent.guardrails.gateway import GuardGateway
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.observability.tracer import Tracer
from deskagent.ports import AgentPorts, LLMPort

IN_SCOPE = sorted(call_id for call_id, label in LABELS.items() if label["typology"][:1] in "SA")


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


async def decide(
    call_id: str,
    change: Callable[[Scripted], Scripted] | None = None,
    world: FakeWorld | None = None,
    llm: LLMPort | None = None,
) -> tuple[Decision, FakeDesk]:
    scripted = scripted_call(call_id)
    if change is not None:
        scripted = change(scripted)
    desk = FakeDesk(world or load_build_set())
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
            ports.knowledge,
            llm or ScriptedLLM(),  # none of these calls is about a fault, so no model is asked
            KeptUnread(),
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

    assert len(typologies) == 21 + 33  # S01-S21, A01-A33


# A lost-access call as Conversation may record it: a fault, with no access level.

LOST = [call_id for call_id in IN_SCOPE if LABELS[call_id]["case_type"] == "incident"]


def with_need(**changes: Any) -> Callable[[Scripted], Scripted]:
    def change(scripted: Scripted) -> Scripted:
        need = scripted.facts.needs[0].model_dump() | changes
        facts = scripted.facts.model_dump() | {"needs": [need]}
        return replace(scripted, facts=type(scripted.facts).model_validate(facts))

    return change


def heard(value: object, status: str = "confirmed") -> dict[str, object]:
    return {"value": value, "status": status, "turn": 1}


AS_A_FAULT = with_need(symptom=heard("it says i have no access", "heard"), access_level=None)


@pytest.mark.parametrize("call_id", LOST)
async def test_triage_decides_lost_access_told_as_a_fault(call_id: str) -> None:
    decision, _ = await decide(call_id, AS_A_FAULT)

    assert within(summary(decision), expected(call_id)) == expected(call_id)


async def test_triage_refuses_a_lost_access_report_for_someone_else() -> None:
    someone = with_need(
        symptom=heard("no access", "heard"), access_level=None, principal=heard("E0000000")
    )

    decision, _ = await decide(LOST[0], someone)

    assert isinstance(decision, HandOff) and decision.reason == "not_authorized"


async def test_triage_asks_for_a_workspace_only_heard_before_it_reads_the_history() -> None:
    resource = DATASET["scripts"][LOST[0]]["truth"]["needs"][0]["resource_id"]
    unsure = with_need(
        symptom=heard("no access", "heard"), access_level=None, resource=heard(resource, "heard")
    )

    decision, _ = await decide(LOST[0], unsure)

    assert isinstance(decision, NeedMore) and decision.wanted.slot == "resource"


COVERED = next(c for c in LOST if LABELS[c]["outcome"] == "link_incident")


def twice_covered() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(json.dumps(DATASET))
    ref = LABELS[COVERED]["reference"]
    data["incidents"]["INC-999"] = {**data["incidents"][ref], "incident_ref": "INC-999"}
    return data


def with_a_missing_component() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(json.dumps(DATASET))
    resource = data["resources"][LABELS[COVERED]["service_id"]]
    data["services"][resource["service_id"]]["depends_on"].append("CMP-000")
    return data


@pytest.mark.parametrize("changed", [twice_covered, with_a_missing_component])
async def test_triage_hands_off_lost_access_it_cannot_place(
    changed: Callable[[], dict[str, Any]],
) -> None:
    decision, _ = await decide(COVERED, world=load_world(changed()))

    assert isinstance(decision, HandOff) and decision.reason == "cannot_decide"


def reason_and_case(decision: Decision) -> tuple[str, str]:
    assert isinstance(decision, HandOff)
    return decision.reason, decision.case_type


async def test_triage_labels_a_refused_lost_access_fault_an_incident() -> None:
    someone = with_need(
        symptom=heard("no access", "heard"), access_level=None, principal=heard("E0000000")
    )

    decision, _ = await decide(LOST[0], someone)

    assert reason_and_case(decision) == ("not_authorized", "incident")


def fault(statement: str, **extra: Any) -> Callable[[Scripted], Scripted]:
    return with_need(
        statement=statement, symptom=heard(statement, "heard"), access_level=None, **extra
    )


async def test_triage_keeps_a_shared_fault_on_a_lost_workspace_as_a_fault() -> None:
    shared = fault("sync is failing for us", scope=heard(6))

    decision, _ = await decide(LOST[0], shared)

    assert isinstance(decision, NeedMore) and decision.wanted.slot == "service"


async def test_triage_takes_several_people_losing_access_as_lost_access() -> None:
    together = fault("three of us have no access", scope=heard(3, "heard"))

    decision, _ = await decide(COVERED, together)

    assert isinstance(decision, Proceed) and decision.affected_count == 1


async def test_triage_does_not_confirm_a_deadline_a_shared_problem_never_uses() -> None:
    shared = fault("sync is failing for us", resource=None, deadline=heard("16:30", "heard"))

    decision, _ = await decide(LOST[0], shared)

    assert isinstance(decision, NeedMore) and decision.wanted.slot == "service"


async def test_triage_asks_about_a_deadline_only_heard_on_lost_access_told_as_a_fault() -> None:
    hurried = fault("it says i have no access", deadline=heard("16:30", "heard"))

    decision, _ = await decide(LOST[0], hurried)

    assert isinstance(decision, NeedMore) and decision.wanted.slot == "deadline"


async def test_triage_hands_off_a_fault_on_access_removed_for_an_unclear_reason() -> None:
    world = load_build_set()
    unclear = world.model_copy(
        update={
            "entitlements": tuple(
                e.model_copy(update={"removed_reason": "tidied"}) if e.removed else e
                for e in world.entitlements
            )
        }
    )

    decision, _ = await decide(LOST[0], AS_A_FAULT, unclear, NoModel())

    assert reason_and_case(decision) == ("cannot_decide", "incident")
