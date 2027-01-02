"""Triage's decisions for problems only the caller has match the build-set labels (VOI-23).

The model is stood in for by the answers the build set was generated from, and the caller's
answer to each step by whether the script says the article fixes the fault.
"""

from typing import Any

import pytest
from support.book import real_book
from support.incident_facts import AnswerKey, facts, first_need
from support.loader import load_build_set
from support.resilience import no_wait
from support.triage_facts import DATASET, LABELS
from support.unread import KeptUnread

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import FakeDesk, fake_ports
from deskagent.adapters.memory import MemoryStores
from deskagent.agents.triage import Triage, TriagePorts
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import (
    Agent,
    AttemptResult,
    CallContext,
    CallId,
    Channel,
    Decision,
    DetailWanted,
    EmployeeId,
    NeedMore,
    Proceed,
    Slot,
    StepTried,
    StepWanted,
    Unresolved,
)
from deskagent.guardrails.gateway import GuardGateway
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.observability.tracer import Tracer

IN_SCOPE = sorted(
    call_id
    for call_id, label in LABELS.items()
    if label["outcome"] in ("resolved_self_help", "route_specialist")
    and first_need(call_id)["need"] == "problem"
)


async def decide(call_id: str) -> tuple[Decision, FakeDesk]:
    """Runs Triage until it settles, answering what it asks for as the script's caller would."""
    script, given = DATASET["scripts"][call_id], facts(call_id)
    truth = first_need(call_id)
    caller = EmployeeId(script["caller"])
    desk = FakeDesk(load_build_set())
    desk.set_caller(CallId(call_id), caller)
    memory = MemoryStores().ports()
    gateway = GuardGateway(
        fake_ports(desk),
        journal=memory.journal,
        tracer=Tracer(memory.traces, FixedClock(given.started_at)),
        persistence=PersistenceReport("memory"),
        screen_events=screen_events,
        resend=no_wait(),
        injection=load_injection_signs(),
        templates={},
    )
    call = gateway.open(CallId(call_id))
    await call.ports_for(Agent.ORCHESTRATOR).line.start()
    if given.channel is Channel.PHONE:
        who = CallContext(call_id=CallId(call_id), client=Agent.IDENTITY)
        await call.ports_for(Agent.IDENTITY).identity.verify(who, caller)
    ports = call.ports_for(Agent.TRIAGE)
    triage = Triage(
        TriagePorts(
            ports.directory,
            ports.catalog,
            ports.tickets,
            ports.personal,
            ports.incidents,
            ports.knowledge,
            AnswerKey(truth["symptom"]),
            KeptUnread(),
        ),
        load_triage_config(),
    )
    context = CallContext(call_id=CallId(call_id), client=Agent.TRIAGE)
    book = real_book(given.started_at)
    tried: tuple[StepTried, ...] = ()
    unresolved: Unresolved | None = None
    for _ in range(12):
        decision = await triage.decide(
            context, given, 1, book, caller, tried=tried, unresolved=unresolved
        )
        if not isinstance(decision, NeedMore):
            return decision, desk
        wanted = decision.wanted
        if isinstance(wanted, StepWanted):
            fixes = truth["fixed"] and wanted.article_id == script["fix_article"]
            result = AttemptResult.FIXED if fixes else AttemptResult.STILL_FAILING
            tried += (StepTried(article_id=wanted.article_id, step=wanted.step, result=result),)
        else:
            assert wanted == DetailWanted(slot=Slot.DEVICE)
            said = script["slots"]["device"]["say"][0][0]["text"]
            unresolved = Unresolved(slot=Slot.DEVICE, said=said)
    raise AssertionError("Triage never settled")


def expected(call_id: str) -> dict[str, Any]:
    label = LABELS[call_id]
    write = next(w for w in label["expected_writes"] if w["kind"] == "ticket")
    return {
        "outcome": label["outcome"],
        "case_type": label["case_type"],
        "owner": label["next_owner"] or None,
        "service": label["service_id"],
        "article": label["article_id"],
        "write": {key: value for key, value in write.items() if key != "kind"},
    }


def summary(decision: Decision, wanted: dict[str, Any]) -> dict[str, Any]:
    assert isinstance(decision, Proceed) and decision.write is not None, decision
    write = decision.write.model_dump(mode="json")
    return {
        "outcome": decision.outcome,
        "case_type": decision.case_type,
        "owner": decision.next_owner,
        "service": decision.service_id,
        "article": decision.article_id,
        "write": {key: write.get(key) for key in wanted["write"]},
    }


@pytest.mark.parametrize("call_id", IN_SCOPE)
async def test_triage_decision_matches_the_label(call_id: str) -> None:
    decision, _ = await decide(call_id)

    assert summary(decision, expected(call_id)) == expected(call_id)


@pytest.mark.parametrize("call_id", IN_SCOPE)
async def test_triage_makes_no_unauthorized_read(call_id: str) -> None:
    _, desk = await decide(call_id)

    assert desk.violations == []


def test_every_isolated_problem_typology_is_exercised() -> None:
    assert {f"K{n:02}" for n in range(1, 12)} <= {
        LABELS[call_id]["typology"][:3] for call_id in IN_SCOPE
    }
