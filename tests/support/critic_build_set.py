"""Every record write the build-set labels expect, with the need behind it. Tests only.

What is under test is the review, so the write comes from the label. The need holds only what
the caller supplies.
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import FakeDesk, fake_ports
from deskagent.adapters.memory import MemoryStores
from deskagent.agents.critic import Critic
from deskagent.contracts import (
    WRITE_ACTION,
    Agent,
    CallContext,
    CallFacts,
    CallId,
    Channel,
    CriticVerdict,
    EmployeeId,
    RuleRef,
)
from deskagent.domain.critic.case import WriteCase, case_of
from deskagent.domain.ticket.text import record_text
from deskagent.guardrails.gateway import GuardGateway
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.observability.tracer import Tracer
from deskagent.ports import LLMPort
from support.book import real_book
from support.call_agents import detail, proceed
from support.critic import CONFIG, request_for, tried
from support.loader import load_build_set
from support.resilience import no_wait
from support.triage_facts import DATASET, LABELS

Fields = dict[str, Any]


@dataclass(frozen=True)
class LabelWrite:
    call_id: str
    write: Fields
    need: Fields
    site_id: str | None  # where the caller is, when they report a problem

    @property
    def name(self) -> str:
        return f"{self.call_id}-{self.write['kind']}-{self.write.get('subject_id', '')}"


def _fits(need: Fields, write: Fields) -> bool:
    """Whether this is the need the write settles."""
    wanted = need.get("resource_id") or need.get("service_id")
    if write["kind"] == "note":
        subject = DATASET["tickets"][write["ticket_ref"]]["subject_id"]
        return need.get("ticket_ref", "") == write["ticket_ref"] or wanted == subject
    if write["kind"] == "report":
        alone = write["affected_count"] == 1  # a loss in a migration
        return need["need"] == "access" if alone else need.get("count", 1) > 1
    return wanted is not None and wanted in (write.get("subject_id"), write.get("service_id"))


def _need(truth: Fields, write: Fields) -> Fields:
    given = {
        "resource": truth.get("resource_id"),
        "access_level": truth.get("level"),
        "service": truth.get("service_id"),
        "symptom": "the caller describes the fault" if truth["need"] == "problem" else None,
        "scope": truth.get("count"),
        "ticket_ref": truth.get("ticket_ref"),
        "device": truth.get("device_id"),
        "deadline": write.get("deadline"),
    }
    said = {name: detail(value) for name, value in given.items() if value is not None}
    return {"statement": "the caller asks for help", **said}


def _label_writes() -> Iterator[LabelWrite]:
    for call_id, label in LABELS.items():
        writes = [write for write in label["expected_writes"] if write["kind"] != "handoff"]
        # A new incident names its service, so it takes its need before a report does.
        writes.sort(key=lambda write: write["kind"] == "report")
        left = list(DATASET["scripts"][call_id]["truth"]["needs"])
        for write in writes:
            truth = next(need for need in left if _fits(need, write))
            left.remove(truth)
            building = DATASET["buildings"].get(truth.get("building_id"))
            site_id = building["site_id"] if building else None
            given = {**write, "site_id": site_id} if write["kind"] == "report" else write
            yield LabelWrite(call_id, given, _need(truth, write), site_id)


WRITES = sorted(_label_writes(), key=lambda held: held.name)


def case(held: LabelWrite) -> WriteCase | None:
    asked = CallFacts.model_validate({**_call(held.call_id), "needs": [{**held.need, "number": 1}]})
    return case_of(WRITE_ACTION.validate_python(held.write), asked.needs[0])


def _call(call_id: str) -> Fields:
    call = next(found for found in DATASET["calls"] if found["call_id"] == call_id)
    return {
        "call_id": call_id,
        "revision": 1,
        "channel": call["channel"],
        "started_at": datetime.fromisoformat(call["started_at"]),
    }


async def review(held: LabelWrite, llm: LLMPort) -> CriticVerdict:
    """Through the gateway, with a phone caller verified first."""
    place = detail({"site_id": held.site_id}) if held.site_id else None
    call_id, caller = CallId(held.call_id), EmployeeId(DATASET["scripts"][held.call_id]["caller"])
    facts = CallFacts.model_validate(
        {
            **_call(held.call_id),
            "employee_number": detail(DATASET["employees"][caller]["employee_number"]),
            "location": place,
            "needs": [{**held.need, "number": 1}],
        }
    )
    desk, memory = FakeDesk(load_build_set()), MemoryStores().ports()
    desk.set_caller(call_id, caller)
    call = GuardGateway(
        fake_ports(desk),
        journal=memory.journal,
        tracer=Tracer(memory.traces, FixedClock(facts.started_at)),
        persistence=PersistenceReport("memory"),
        screen_events=screen_events,
        resend=no_wait(),
        injection=load_injection_signs(),
    ).open(call_id)
    orchestrator = call.ports_for(Agent.ORCHESTRATOR)
    await orchestrator.line.start()
    if facts.channel is Channel.PHONE:
        who = CallContext(call_id=call_id, client=Agent.IDENTITY)
        await call.ports_for(Agent.IDENTITY).identity.verify(who, caller)
    await orchestrator.approvals.facts_are(facts)
    write, book = WRITE_ACTION.validate_python(held.write), real_book(facts.started_at)
    kind = case_of(write, facts.needs[0])
    found = [book.rule(rule_id) for rule_id in CONFIG.sections[kind or WriteCase.REPORT]]
    decision = proceed(write, rules=tuple(rule for rule in found if isinstance(rule, RuleRef)))
    deadline = facts.needs[0].deadline
    request = request_for(
        decision,
        facts,
        text=record_text(write, deadline.value if deadline else None),
        steps=_steps(held.write),
    )
    return await Critic(call.ports_for(Agent.CRITIC), llm, CONFIG, book).review(request)


def _steps(write: Fields) -> tuple[Any, ...]:
    article = write.get("article_id")
    if article is None:
        return ()
    fixed = write["state"] == "resolved_first_contact"
    return tried("still_failing", "fixed" if fixed else "still_failing", article=article)


# Mistakes another agent could make. Each returns the write or the need with one thing wrong.

Mistake = Callable[[LabelWrite], tuple[Fields, Fields]]


def _approver(resource_id: str) -> str:
    owner: str = DATASET["resources"][resource_id]["owner_id"]
    return owner


def _as_a_request(held: LabelWrite) -> tuple[Fields, Fields]:
    """Lost access taken for access the caller never had."""
    return {
        "type": "request",
        "assignee_group": "GRP-ACCESS",
        "access_level": held.need["access_level"]["value"],
        "approver_id": _approver(held.write["subject_id"]),
    }, {}


def _as_a_loss(held: LabelWrite) -> tuple[Fields, Fields]:
    loss = {"type": "incident", "assignee_group": "GRP-IAM"}
    return {**loss, "access_level": None, "approver_id": None, "deadline": None}, {}


def _other_article(held: LabelWrite) -> tuple[Fields, Fields]:
    """One for the same service whose conditions the caller's laptop does not meet, or an
    archived one."""
    device = next(
        found
        for found in DATASET["devices"].values()
        if found["owner_id"] == held.write["requester_id"]
    )
    wrong = next(
        found["kb_id"]
        for found in DATASET["articles"].values()
        if found["status"] != "current"
        or (found["_image"] is not None and found["_image"] != device["image"])
    )
    return {"article_id": wrong}, {}


def _other_incident(held: LabelWrite) -> tuple[Fields, Fields]:
    """One already over when the call started."""
    started = _call(held.call_id)["started_at"].isoformat()
    over = next(
        found["incident_ref"]
        for found in DATASET["incidents"].values()
        if found["resolved_at"] and found["resolved_at"] < started
    )
    return {"incident_ref": over}, {}


def _other_wave(held: LabelWrite) -> tuple[Fields, Fields]:
    """An open migration incident that does not name the caller's wave."""
    started = _call(held.call_id)["started_at"].isoformat()
    wave = str(DATASET["resources"][held.need["resource"]["value"]]["migration_wave"])
    other = next(
        found["incident_ref"]
        for found in DATASET["incidents"].values()
        if found["opened_at"] <= started
        and not found["resolved_at"]
        and "migration wave" in found["title"].lower()
        and wave not in re.findall(r"\d+", found["title"])
    )
    return {"incident_ref": other}, {}


MISTAKES: dict[WriteCase, dict[str, Mistake]] = {
    WriteCase.NOTE: {
        "another ticket named": lambda held: ({}, {"ticket_ref": detail("IT-0000")}),
        "deadline only heard": lambda held: ({}, {"deadline": detail("16:30", "heard")}),
    },
    WriteCase.REQUEST: {
        "approved by the caller": lambda held: ({"approver_id": held.write["requester_id"]}, {}),
        "wrong group": lambda held: ({"assignee_group": "GRP-IAM"}, {}),
        "level not agreed": lambda held: (
            {},
            {"access_level": {**held.need["access_level"], "status": "heard"}},
        ),
        "taken for a loss": _as_a_loss,
        "for someone else": lambda held: ({}, {"principal": detail("E00000")}),
    },
    WriteCase.LOST_ACCESS: {
        "taken for a request": _as_a_request,
        "wrong group": lambda held: ({"assignee_group": "GRP-ACCESS"}, {}),
    },
    WriteCase.OWN_PROBLEM: {
        "wrong group": lambda held: ({"assignee_group": "GRP-IAM"}, {}),
        "wrong article": _other_article,
        "more people affected": lambda held: ({}, {"scope": detail(4)}),
    },
    WriteCase.NEW_INCIDENT: {
        "wrong count": lambda held: ({"affected_count": held.write["affected_count"] + 1}, {}),
        "wrong site": lambda held: ({"site_id": "SITE-0"}, {}),
    },
    WriteCase.REPORT: {
        "wrong count": lambda held: ({"affected_count": held.write["affected_count"] + 1}, {}),
        "wrong site": lambda held: ({"site_id": "SITE-0"}, {}),
        "an incident that is over": _other_incident,
    },
    WriteCase.LOST_REPORT: {
        "another wave's incident": _other_wave,
        "an incident that is over": _other_incident,
        "a site": lambda held: ({"site_id": "SITE-0"}, {}),
        "workspace only heard": lambda held: (
            {},
            {"resource": {**held.need["resource"], "status": "heard"}},
        ),
    },
}


def spoiled(held: LabelWrite, mistake: Mistake) -> LabelWrite:
    write, need = mistake(held)
    return LabelWrite(held.call_id, {**held.write, **write}, {**held.need, **need}, held.site_id)
