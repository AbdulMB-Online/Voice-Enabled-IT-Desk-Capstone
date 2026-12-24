"""The merged Triage and Ticket, behind the interfaces the orchestrator uses."""

import pytest
from support.book import real_book
from support.call_agents import detail, the_facts
from support.gateway import GuardedWorld
from support.world import ANA

from deskagent.adapters.no_model import NoModel
from deskagent.agents.plugged_in import PluggedInTicket, PluggedInTriage
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import (
    Agent,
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


async def test_ticket_proposes_the_same_words_after_a_refusal_until_it_can_reword() -> None:
    """VOI-24 rewords. Until then the orchestrator sees the same proposal and hands off."""
    world = await GuardedWorld().started()
    ticket = PluggedInTicket(world.ports(Agent.TICKET), world.call_id, real_book())
    decision = await (await triage()).decide(
        TriageRequest(facts=FACTS, need_number=1, identity=VERIFIED)
    )
    assert isinstance(decision, Proceed)

    first = ticket.propose(decision, FACTS)

    assert ticket.propose(decision, FACTS, (CriticCode.SUMMARY_OVERCLAIMS,)) == first


async def test_triage_sends_a_shared_password_to_security_before_identity() -> None:
    shared = the_facts({"statement": "i gave my password to a caller"})

    decision = await (await triage()).urgent(shared)

    assert decision is not None and decision.reason is HandoffReason.SUSPECTED_COMPROMISE
