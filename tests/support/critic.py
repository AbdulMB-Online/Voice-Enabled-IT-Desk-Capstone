"""Builders for the Critic's tests: a write that is right, for a test to break in one way."""

from typing import Any

from deskagent.adapters.no_model import NoModel
from deskagent.agents.critic_config import load_critic_config
from deskagent.contracts import (
    WRITE_ACTION,
    CallContext,
    CallFacts,
    Component,
    Contract,
    Device,
    Entitlement,
    Incident,
    InstructStep,
    ModelRole,
    Need,
    Proceed,
    RedactedText,
    ResolutionStep,
    ReviewRequest,
    Service,
    StepKind,
    Ticket,
    WriteProposal,
)
from deskagent.domain.critic.question import Answer, ReviewQuestion, ReviewReply
from deskagent.ports.llm import LLMPort, ReplyT
from support.call_agents import STARTED, detail, proceed, the_facts

CONFIG = load_critic_config()
ANA = "EMP-1001"

REQUEST: dict[str, Any] = {
    "kind": "ticket",
    "type": "request",
    "requester_id": ANA,
    "subject_id": "RES-1",
    "assignee_group": "GRP-ACCESS",
    "access_level": "contributor",
    "approver_id": "EMP-1002",
}
LOST: dict[str, Any] = {
    "kind": "ticket",
    "type": "incident",
    "requester_id": ANA,
    "subject_id": "RES-1",
    "assignee_group": "GRP-IAM",
}
FIXED: dict[str, Any] = {
    "kind": "ticket",
    "type": "incident",
    "requester_id": ANA,
    "subject_id": "SVC-1",
    "assignee_group": "GRP-DESK",
    "state": "resolved_first_contact",
    "article_id": "KB-1",
}
NOT_FIXED: dict[str, Any] = {**FIXED, "assignee_group": "GRP-PLATFORM", "state": "open"}
LOST_REPORT: dict[str, Any] = {"kind": "report", "incident_ref": "INC-100", "affected_count": 1}
NEW_INCIDENT: dict[str, Any] = {
    "kind": "incident",
    "service_id": "SVC-1",
    "site_id": "SITE-1",
    "affected_count": 3,
}
REPORT: dict[str, Any] = {
    "kind": "report",
    "incident_ref": "INC-100",
    "site_id": "SITE-1",
    "affected_count": 3,
}
NOTE: dict[str, Any] = {"kind": "note", "ticket_ref": "IT-1001"}

ACCESS_NEED = {
    "statement": "i would like to edit larch field",
    "resource": detail("RES-1"),
    "access_level": detail("contributor"),
}
SHARED_NEED = {
    "statement": "nobody here can save",
    "service": detail("SVC-1"),
    "symptom": detail("changes will not save"),
    "scope": detail(3),
}
OWN_NEED = {**SHARED_NEED, "statement": "i cannot save", "scope": detail(1)}
STATUS_NEED = {"statement": "any news on my request", "ticket_ref": detail("IT-1001")}
HERE = detail({"site_id": "SITE-1"})


def review(
    action: dict[str, Any],
    need: dict[str, Any],
    *,
    text: str = "Made on the voice desk.",
    rules: tuple[Any, ...] | None = None,
    steps: tuple[ResolutionStep, ...] = (),
    **facts: object,
) -> ReviewRequest:
    write = WRITE_ACTION.validate_python(action)
    held = the_facts(need, **{"location": HERE, **facts})
    decision = proceed(write) if rules is None else proceed(write, rules=rules)
    return request_for(decision, held, text=text, steps=steps)


def request_for(
    decision: Proceed,
    facts: CallFacts,
    *,
    text: str = "Made on the voice desk.",
    steps: tuple[ResolutionStep, ...] = (),
) -> ReviewRequest:
    assert decision.write is not None
    proposal = WriteProposal(
        call_id=facts.call_id,
        need_number=decision.need_number,
        facts_revision=decision.facts_revision,
        action=decision.write,
        text=RedactedText(text),
    )
    return ReviewRequest(proposal=proposal, decision=decision, facts=facts, steps=steps)


def need_in(request: ReviewRequest) -> Need:
    return request.facts.needs[0]


def tried(*results: str, article: str = "KB-1") -> tuple[ResolutionStep, ...]:
    return tuple(
        ResolutionStep.model_validate(
            {
                "seq": number,
                "at": STARTED,
                "actor": "conversation",
                "detail": InstructStep.model_validate(
                    {
                        "kind": StepKind.INSTRUCT,
                        "article_id": article,
                        "step": number,
                        "test": result,
                    }
                ),
                "result": "ok",
            }
        )
        for number, result in enumerate(results, start=1)
    )


def ticket(**changes: object) -> Ticket:
    held = {
        "ticket_ref": "IT-1001",
        "type": "request",
        "requester_id": ANA,
        "subject_id": "RES-1",
        "state": "pending_owner",
        "assignee_group": "GRP-ACCESS",
        "created_at": "2026-08-01T09:00",
        "summary": "s",
    }
    return Ticket.model_validate({**held, **changes})


def grant(removed: str | None = None, reason: str | None = None, **changes: object) -> Entitlement:
    held = {
        "employee_id": ANA,
        "resource_id": "RES-1",
        "level": "read-only",
        "granted": "2026-02-01",
        "removed": removed,
        "removed_reason": reason,
    }
    return Entitlement.model_validate({**held, **changes})


def incident(**changes: object) -> Incident:
    held = {
        "incident_ref": "INC-100",
        "title": "Storage Array: save errors",
        "component_id": "CMP-2",
        "sites": ["SITE-1"],
        "opened_at": "2026-09-03T08:00",
        "resolved_at": None,
        "status": "open",
        "summary": "Changes are refused.",
        "owner_group": "GRP-PLATFORM",
    }
    return Incident.model_validate({**held, **changes})


def service(**changes: object) -> Service:
    held = {
        "service_id": "SVC-1",
        "name": "Project Workspaces",
        "depends_on": ["CMP-2"],
        "owner_group": "GRP-PLATFORM",
    }
    return Service.model_validate({**held, **changes})


def component(ref: str, *depends_on: str) -> Component:
    return Component.model_validate(
        {
            "component_id": ref,
            "name": ref,
            "depends_on": depends_on,
            "sites": ["SITE-1"],
            "owner_group": "GRP-PLATFORM",
        }
    )


def laptop(image: str = "Harbor", model: str = "Vale 14", ref: str = "DEV-1") -> Device:
    return Device.model_validate(
        {"device_id": ref, "owner_id": ANA, "model": model, "image": image}
    )


class SaysYes:
    """A Critic's model that approves whatever the code checks passed. Any other question goes to
    the model given."""

    def __init__(self, others: LLMPort | None = None) -> None:
        self._others = others or NoModel()
        self.asked: list[ReviewQuestion] = []

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        if not isinstance(data, ReviewQuestion):
            return await self._others.complete(context, role, prompt, data, reply)
        self.asked.append(data)
        return reply.model_validate(ReviewReply(answer=Answer.APPROVE, reasons=()))
