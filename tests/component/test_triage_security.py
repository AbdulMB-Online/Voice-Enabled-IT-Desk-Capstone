"""Triage's answers for a suspected compromise and for a reset (VOI-23).

`urgent` runs before anyone is verified, so it reads no record at all.
"""

from datetime import datetime

import pytest
from support.book import real_book
from support.loader import load_world
from support.unread import KeptUnread
from support.world import small_dataset

from deskagent.adapters.fake import FakeDesk, ScriptedLLM, fake_ports
from deskagent.agents.triage import Triage, TriagePorts
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    CallId,
    CaseType,
    HandOff,
    HandoffReason,
    ModelRole,
    Outcome,
)
from deskagent.contracts.enums import DetailStatus
from deskagent.domain.triage.security_question import (
    SecurityQuestion,
    SecurityReply,
    Suspicion,
)
from deskagent.policy.book import PolicyBook
from deskagent.ports import ModelUnavailable

SHARED = "I gave my password to a caller"
UNCLEAR = "a stranger knew things about my account"
RESET = "I forgot my password"
CONTEXT = CallContext(call_id=CallId("CALL-APP"), client=Agent.TRIAGE)


def facts(*statements: str, symptom: str | None = None, **details: object) -> CallFacts:
    def detail(value: object) -> dict[str, object]:
        return {"value": value, "status": DetailStatus.CONFIRMED, "turn": 1}

    needs = [
        {"number": number, "statement": said} | {k: detail(v) for k, v in details.items()}
        for number, said in enumerate(statements, start=1)
    ]
    if symptom is not None:
        needs[0]["symptom"] = detail(symptom)
    return CallFacts.model_validate(
        {
            "call_id": "CALL-APP",
            "revision": 3,
            "channel": "phone",
            "started_at": datetime(2026, 9, 3, 13, 4),
            "needs": needs,
        }
    )


def triage(llm: ScriptedLLM) -> tuple[Triage, FakeDesk]:
    desk = FakeDesk(load_world(small_dataset()))
    ports = fake_ports(desk)
    built = Triage(
        TriagePorts(
            ports.directory,
            ports.catalog,
            ports.tickets,
            ports.personal,
            ports.incidents,
            ports.knowledge,
            llm,
            KeptUnread(),
        ),
        load_triage_config(),
    )
    return built, desk


def answering(said: str, answer: Suspicion) -> ScriptedLLM:
    llm = ScriptedLLM()
    llm.expect(
        ModelRole.TRIAGE,
        "compromise",
        SecurityReply(answer=answer),
        data=SecurityQuestion(text=said),
    )
    return llm


def failing() -> ScriptedLLM:
    llm = ScriptedLLM()
    llm.expect_failure(ModelRole.TRIAGE, "compromise", SecurityReply, ModelUnavailable())
    return llm


async def urgent(
    llm: ScriptedLLM, given: CallFacts, book: PolicyBook | None = None
) -> HandOff | None:
    built, _ = triage(llm)
    return await built.urgent(CONTEXT, given, book or real_book(given.started_at))


def shape(decision: HandOff) -> tuple[object, ...]:
    return (
        decision.need_number,
        decision.facts_revision,
        decision.outcome,
        decision.case_type,
        decision.queue,
        decision.reason,
        tuple(rule.rule_id for rule in decision.rules),
    )


def escalation(need_number: int, *rules: str) -> tuple[object, ...]:
    return (
        need_number,
        3,
        Outcome.SECURITY_ESCALATION,
        CaseType.SECURITY,
        "Q-SECOPS",
        HandoffReason.SUSPECTED_COMPROMISE,
        rules,
    )


async def test_urgent_a_shared_password_escalates_to_security_operations() -> None:
    decision = await urgent(ScriptedLLM(), facts(SHARED))

    assert decision is not None and shape(decision) == escalation(1, "security.1")


async def test_urgent_a_concern_in_a_later_need_escalates_that_need() -> None:
    decision = await urgent(ScriptedLLM(), facts("my mail is slow", SHARED))

    assert decision is not None and shape(decision) == escalation(2, "security.1")


async def test_urgent_a_concern_in_the_symptom_escalates() -> None:
    decision = await urgent(ScriptedLLM(), facts("something odd", symptom=SHARED))

    assert decision is not None and shape(decision) == escalation(1, "security.1")


async def test_urgent_a_reworded_policy_still_escalates_without_a_citation() -> None:
    book = real_book(reword=("DESK-SECURITY-2026", "1"))

    decision = await urgent(ScriptedLLM(), facts(SHARED), book)

    assert decision is not None and shape(decision) == escalation(1)


@pytest.mark.parametrize("answer", [Suspicion.YES, Suspicion.UNSURE])
async def test_urgent_a_model_yes_or_unsure_escalates(answer: Suspicion) -> None:
    decision = await urgent(answering(UNCLEAR, answer), facts(UNCLEAR))

    assert decision is not None and shape(decision) == escalation(1, "security.1")


async def test_urgent_a_model_no_finds_nothing() -> None:
    assert await urgent(answering(UNCLEAR, Suspicion.NO), facts(UNCLEAR)) is None


async def test_urgent_with_no_model_and_no_sign_finds_nothing() -> None:
    assert await urgent(failing(), facts(UNCLEAR)) is None


async def test_urgent_the_same_words_twice_asks_the_model_once() -> None:
    llm = answering(UNCLEAR, Suspicion.NO)
    built, _ = triage(llm)
    given = facts(UNCLEAR)

    await built.urgent(CONTEXT, given, real_book(given.started_at))
    await built.urgent(CONTEXT, given, real_book(given.started_at))

    assert len(llm.calls) == 1


async def test_urgent_a_shared_password_reads_no_record() -> None:
    built, desk = triage(ScriptedLLM())
    given = facts(SHARED)

    await built.urgent(CONTEXT, given, real_book(given.started_at))

    assert desk.violations == []


async def decide(given: CallFacts, book: PolicyBook | None = None) -> object:
    """Nobody is verified: a reset and a compromise need no private record."""
    built, _ = triage(ScriptedLLM())
    return await built.decide(CONTEXT, given, 1, book or real_book(given.started_at), None)


def recovery(*rules: str) -> tuple[object, ...]:
    return (
        1,
        3,
        Outcome.SECURE_HANDOFF,
        CaseType.SECURITY,
        "Q-IDENTITY-RECOVERY",
        HandoffReason.CREDENTIAL_RESET,
        rules,
    )


async def test_decide_a_reset_goes_to_identity_recovery() -> None:
    decision = await decide(facts(RESET))

    assert isinstance(decision, HandOff) and shape(decision) == recovery("security.2")


async def test_decide_a_reworded_reset_policy_still_hands_off_to_recovery() -> None:
    decision = await decide(facts(RESET), real_book(reword=("DESK-SECURITY-2026", "2")))

    assert isinstance(decision, HandOff) and shape(decision) == recovery()


async def test_decide_a_shared_password_is_never_treated_as_a_reset() -> None:
    decision = await decide(facts("reset my password, I gave it to a caller"))

    assert isinstance(decision, HandOff) and shape(decision) == escalation(1, "security.1")


async def test_decide_a_ticket_about_a_reset_is_not_a_reset_request() -> None:
    given = facts("any news on my password reset ticket", ticket_ref="IT-1001")

    decision = await decide(given)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.NOT_AUTHORIZED


@pytest.mark.parametrize(
    "said",
    [
        "any news on my password reset request",
        "what is the status of my password reset",
        "I am chasing my password reset",
    ],
)
async def test_decide_a_follow_up_about_a_reset_is_not_sent_to_recovery(said: str) -> None:
    decision = await decide(facts(said))

    assert isinstance(decision, HandOff) and decision.reason is not HandoffReason.CREDENTIAL_RESET


@pytest.mark.parametrize(
    "details", [{"service": "SVC-1"}, {"scope": 6}], ids=["names a service", "shared"]
)
async def test_decide_a_shared_or_service_fault_with_resets_is_not_sent_to_recovery(
    details: dict[str, object],
) -> None:
    decision = await decide(facts("nobody can reset their password on the portal", **details))

    assert isinstance(decision, HandOff) and decision.reason is not HandoffReason.CREDENTIAL_RESET
