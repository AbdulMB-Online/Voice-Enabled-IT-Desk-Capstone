"""The merged Triage and Ticket, behind the interfaces the orchestrator uses."""

import pytest
from support.book import real_book
from support.call_agents import NOTE, detail, proceed, the_facts
from support.gateway import GuardedWorld
from support.world import ANA

from deskagent.adapters.no_model import NoModel
from deskagent.agents.plugged_in import PluggedInTicket, PluggedInTriage
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import (
    Agent,
    CallFacts,
    CaseType,
    CriticCode,
    DetailWanted,
    EmployeeId,
    HandOff,
    HandoffReason,
    IdentityResult,
    NeedMore,
    Proceed,
    Slot,
    TicketStatus,
    TriageRequest,
    Verification,
)
from deskagent.domain.ticket.text import plain_text

FACTS = the_facts({"statement": "check my ticket", "ticket_ref": detail("IT-1001")})
VERIFIED = IdentityResult(
    verification=Verification.VERIFIED_SESSION, employee_id=EmployeeId(ANA), attempts=0
)


async def triage() -> PluggedInTriage:
    world = await GuardedWorld().started()
    return PluggedInTriage(world.ports(Agent.TRIAGE), NoModel(), load_triage_config(), real_book())


async def test_triage_asks_for_the_number_before_identity_has_been_tried() -> None:
    decision = await (await triage()).decide(TriageRequest(facts=FACTS, need_number=1))

    assert decision == NeedMore(
        need_number=1,
        facts_revision=1,
        case_type=CaseType.STATUS_FOLLOWUP,
        wanted=DetailWanted(slot=Slot.EMPLOYEE_ID),
    )


async def test_triage_says_what_kind_of_case_it_is_asking_about() -> None:
    fault = the_facts({"symptom": detail("it will not save")})

    decision = await (await triage()).decide(
        TriageRequest(facts=fault, need_number=1, identity=VERIFIED)
    )

    assert isinstance(decision, NeedMore) and decision.case_type is CaseType.INCIDENT


async def test_triage_gives_the_status_of_the_ticket_it_read() -> None:
    decision = await (await triage()).decide(
        TriageRequest(facts=FACTS, need_number=1, identity=VERIFIED)
    )

    assert isinstance(decision, Proceed) and decision.ticket_status == TicketStatus(
        ticket_ref="IT-1001", state="pending_owner", owner="GRP-ACCESS"
    )


@pytest.mark.parametrize(
    ("verification", "reason"),
    [
        (Verification.DENIED, HandoffReason.VERIFICATION_DENIED),
        (Verification.UNAVAILABLE, HandoffReason.VERIFICATION_UNAVAILABLE),
        (Verification.NOT_VERIFIED, HandoffReason.VERIFICATION_UNAVAILABLE),
    ],
)
async def test_triage_hands_off_with_the_reason_verification_failed(
    verification: Verification, reason: HandoffReason
) -> None:
    failed = IdentityResult(verification=verification, attempts=1)

    decision = await (await triage()).decide(
        TriageRequest(facts=FACTS, need_number=1, identity=failed)
    )

    assert isinstance(decision, HandOff) and decision.reason is reason


async def test_triage_decides_for_a_verified_caller() -> None:
    decision = await (await triage()).decide(
        TriageRequest(facts=FACTS, need_number=1, identity=VERIFIED)
    )

    assert isinstance(decision, Proceed)


async def test_triage_passes_a_decline_on() -> None:
    decision = await (await triage()).decide(
        TriageRequest(facts=FACTS, need_number=1, identity=VERIFIED, declined=True)
    )

    assert isinstance(decision, Proceed) and decision.write is None


async def proposed(facts: CallFacts, *refused_for: CriticCode) -> tuple[str, str]:
    """The words of the first proposal, and of the one made after a refusal."""
    world = await GuardedWorld().started()
    ticket = PluggedInTicket(world.ports(Agent.TICKET), world.call_id, real_book())
    first = ticket.propose(proceed(), facts)
    second = ticket.propose(proceed(), facts, refused_for)
    assert first is not None and second is not None
    return first.text, second.text


@pytest.mark.parametrize("code", [CriticCode.SUMMARY_OVERCLAIMS, CriticCode.SECRET_IN_SUMMARY])
async def test_ticket_uses_plain_words_after_a_refusal_of_the_text(code: CriticCode) -> None:
    _, second = await proposed(FACTS, code)

    assert second == plain_text(NOTE)


async def test_ticket_keeps_its_words_when_the_refusal_was_not_about_them() -> None:
    first, second = await proposed(FACTS, CriticCode.WRONG_TARGET)

    assert second == first


async def test_ticket_keeps_its_words_when_plain_ones_would_lose_the_deadline() -> None:
    """The proposal has then been refused before, so the need is handed off."""
    with_deadline = the_facts({"ticket_ref": detail("IT-1001"), "deadline": detail("16:30")})

    first, second = await proposed(with_deadline, CriticCode.SUMMARY_OVERCLAIMS)

    assert second == first


async def test_triage_sends_a_shared_password_to_security_before_identity() -> None:
    shared = the_facts({"statement": "i gave my password to a caller"})

    decision = await (await triage()).urgent(shared)

    assert decision is not None and decision.reason is HandoffReason.SUSPECTED_COMPROMISE
