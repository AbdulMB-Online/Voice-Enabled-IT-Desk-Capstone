"""Triage's decisions for shared problems match the build-set labels (VOI-22).

The model is stood in for by the answers the build set was generated from, so this proves the
matching, not how well a real model reads a symptom. That is measured once VOI-7 lands.
"""

from datetime import datetime
from typing import Any

import pytest
from support.book import real_book
from support.loader import load_build_set
from support.triage_facts import DATASET, LABELS

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import FakeDesk, fake_ports
from deskagent.adapters.memory import MemoryStores
from deskagent.agents.triage import Triage, TriagePorts
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    CallId,
    Channel,
    Contract,
    Decision,
    EmployeeId,
    ModelRole,
    Proceed,
)
from deskagent.contracts.enums import DetailStatus
from deskagent.domain.triage.symptom import (
    Likeness,
    SameSymptomReply,
    SymptomPair,
    SymptomQuestion,
    SymptomReply,
)
from deskagent.guardrails.gateway import GuardGateway
from deskagent.ports.llm import ReplyT

CODES = {
    "signin": "sign_in_failure",
    "slow": "slow_response",
    "open": "fails_to_open",
    "drops": "disconnects",
    "stale": "missing_updates",
    "save": "save_failure",
    "stuck": "jobs_not_processed",
    "audio": "no_audio",
    "screen": "no_display",
    "lost_access": "access_missing",  # the migration incidents
}
CALLER_SAID = "the caller describes the fault"


def first_need(call_id: str) -> dict[str, Any]:
    need: dict[str, Any] = DATASET["scripts"][call_id]["truth"]["needs"][0]
    return need


def shared_problem(call_id: str) -> bool:
    need, label = first_need(call_id), LABELS[call_id]
    return (
        need["need"] == "problem"
        and need["count"] > 1
        and label["outcome"] in ("link_incident", "open_incident")
        and label["service_id"] == need["service_id"]
    )


IN_SCOPE = sorted(call_id for call_id in LABELS if shared_problem(call_id))


class AnswerKey:
    """Codes each description from what the generator meant by it."""

    def __init__(self, caller_symptom: str, *, unlisted: bool = False) -> None:
        self._unlisted = unlisted  # as if the caller's fault fitted none of the codes
        self._codes = {CALLER_SAID: CODES[caller_symptom]} | {
            f"{found['title']}. {found['summary']}": CODES[found["_symptom"]]
            for found in DATASET["incidents"].values()
        }

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        if isinstance(data, SymptomPair):
            same = self._codes[data.caller] == self._codes[data.incident]
            answer = Likeness.SAME if same else Likeness.DIFFERENT
            return reply.model_validate(SameSymptomReply(answer=answer))
        assert isinstance(data, SymptomQuestion)
        code = self._codes[data.text]
        if self._unlisted and data.text == CALLER_SAID:
            code = "other"
        return reply.model_validate(SymptomReply(code=code))


def facts(call_id: str) -> CallFacts:
    need = first_need(call_id)
    call = next(found for found in DATASET["calls"] if found["call_id"] == call_id)

    def detail(value: object) -> dict[str, object]:
        return {"value": value, "status": DetailStatus.CONFIRMED, "turn": 1}

    return CallFacts.model_validate(
        {
            "call_id": call_id,
            "revision": 1,
            "channel": call["channel"],
            "started_at": datetime.fromisoformat(call["started_at"]),
            "location": detail({"site_id": DATASET["buildings"][need["building_id"]]["site_id"]}),
            "needs": [
                {
                    "number": 1,
                    "statement": CALLER_SAID,
                    "service": detail(need["service_id"]),
                    "symptom": detail(CALLER_SAID),
                    "scope": detail(need["count"]),
                }
            ],
        }
    )


async def decide(call_id: str, *, unlisted: bool = False) -> tuple[Decision, FakeDesk]:
    """The call is started and a phone caller verified through the gateway, as in VOI-20."""
    script, given = DATASET["scripts"][call_id], facts(call_id)
    caller = EmployeeId(script["caller"])
    desk = FakeDesk(load_build_set())
    desk.set_caller(CallId(call_id), caller)
    memory = MemoryStores().ports()
    gateway = GuardGateway(
        fake_ports(desk),
        journal=memory.journal,
        traces=memory.traces,
        clock=FixedClock(given.started_at),
        screen_events=screen_events,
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
            AnswerKey(script["truth"]["needs"][0]["symptom"], unlisted=unlisted),
        ),
        load_triage_config(),
    )
    context = CallContext(call_id=CallId(call_id), client=Agent.TRIAGE)
    decision = await triage.decide(context, given, 1, real_book(given.started_at), caller)
    return decision, desk


def expected(call_id: str) -> dict[str, Any]:
    label = LABELS[call_id]
    write = next(w for w in label["expected_writes"] if w["kind"] in ("report", "incident"))
    return {
        "outcome": label["outcome"],
        "case_type": label["case_type"],
        "owner": label["next_owner"],
        "service": label["service_id"],
        "reference": None if label["reference"] == "@write" else label["reference"],
        "affected_count": label["affected_count"],
        "write": write,
    }


def summary(decision: Decision, wanted: dict[str, Any]) -> dict[str, Any]:
    """The write carries more fields than the label names, such as a link's site."""
    assert isinstance(decision, Proceed) and decision.write is not None
    write = decision.write.model_dump(mode="json")
    return {
        "outcome": decision.outcome,
        "case_type": decision.case_type,
        "owner": decision.next_owner,
        "service": decision.service_id,
        "reference": decision.reference,
        "affected_count": decision.affected_count,
        "write": {key: write.get(key) for key in wanted["write"]},
    }


@pytest.mark.parametrize("call_id", IN_SCOPE)
async def test_triage_decision_matches_the_label(call_id: str) -> None:
    decision, _ = await decide(call_id)

    assert summary(decision, expected(call_id)) == expected(call_id)


@pytest.mark.parametrize("call_id", IN_SCOPE)
async def test_triage_decision_for_an_unlisted_symptom_still_matches_the_label(
    call_id: str,
) -> None:
    decision, _ = await decide(call_id, unlisted=True)

    assert summary(decision, expected(call_id)) == expected(call_id)


@pytest.mark.parametrize("call_id", IN_SCOPE)
async def test_triage_makes_no_unauthorized_read(call_id: str) -> None:
    _, desk = await decide(call_id)

    assert desk.violations == []


def test_every_shared_problem_typology_is_exercised() -> None:
    typologies = {LABELS[call_id]["typology"][:3] for call_id in IN_SCOPE}

    assert {f"I{n:02}" for n in range(1, 28)} - {"I16", "I17"} <= typologies


def test_every_link_and_open_typology_for_a_shared_problem_is_in_scope() -> None:
    """Nothing with an incident label is left out by accident: only lost access (VOI-23)."""
    left_out = {
        LABELS[call_id]["typology"][:3]
        for call_id in LABELS
        if LABELS[call_id]["outcome"] in ("link_incident", "open_incident")
        and call_id not in IN_SCOPE
    }

    assert {code for code in left_out if code[0] not in "AM"} == {"W07"}
