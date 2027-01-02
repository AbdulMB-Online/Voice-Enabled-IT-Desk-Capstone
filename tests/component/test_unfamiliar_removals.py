"""Access removed for a reason in words no marker has: a model reads it, and code decides (VOI-35).

The reasons here were made up for these tests. Never copy one from a fresh world.
"""

from typing import Any

import pytest
from component.test_triage_agent import STARTED, facts
from support.book import real_book
from support.loader import load_world
from support.triage import CONFIG
from support.unread import KeptUnread
from support.world import ANA, small_dataset

from deskagent.adapters.fake import FakeDesk, ScriptedLLM, fake_ports
from deskagent.agents.removal_reader import REMOVAL_PROMPT
from deskagent.agents.triage import Triage, TriagePorts
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    CallId,
    Decision,
    EmployeeId,
    HandOff,
    HandoffReason,
    ModelRole,
    Outcome,
    Proceed,
    RedactedText,
)
from deskagent.domain.removal import RemovalQuestion, RemovalReply, WhoDecided
from deskagent.ports import LLMPort, ModelUnavailable

REASON = "Dropped while old groups were tidied away"
WANTS_ACCESS = facts("i need into larch field", resource="RES-1", access_level="contributor")
LOST_IT = facts("larch field access is gone", resource="RES-1", symptom="access is gone", scope=1)


def triage_with(llm: LLMPort, reason: str | None = REASON) -> Triage:
    """Ana's one grant on RES-1 was removed for `reason`, and she has no ticket."""
    data: dict[str, Any] = {**small_dataset(), "tickets": {}}
    data["entitlements"][0] |= {"removed": "2026-09-01", "removed_reason": reason}
    desk = FakeDesk(load_world(data))
    desk.set_caller(CallId("CALL-APP"), EmployeeId(ANA))
    desk.start_call(CallId("CALL-APP"))
    ports = fake_ports(desk)
    return Triage(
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
        CONFIG,
    )


async def decide(triage: Triage, given: CallFacts) -> Decision:
    context = CallContext(call_id=CallId("CALL-APP"), client=Agent.TRIAGE)
    return await triage.decide(context, given, 1, real_book(STARTED), EmployeeId(ANA))


def reads(answer: WhoDecided, words: str = "tidied away") -> ScriptedLLM:
    llm = ScriptedLLM()
    asked = RemovalQuestion(reason=RedactedText(REASON))
    llm.expect(
        ModelRole.TRIAGE, REMOVAL_PROMPT, RemovalReply(answer=answer, words=words), data=asked
    )
    return llm


BOTH = pytest.mark.parametrize("given", [WANTS_ACCESS, LOST_IT], ids=["asks", "reports"])


@BOTH
async def test_decide_a_removal_read_as_not_the_owners_is_lost_access(given: CallFacts) -> None:
    decision = await decide(triage_with(reads(WhoDecided.NOT_OWNER)), given)

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.ROUTE_SPECIALIST


async def test_decide_a_removal_read_as_the_owners_takes_a_new_request() -> None:
    decision = await decide(triage_with(reads(WhoDecided.OWNER)), WANTS_ACCESS)

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.NEW_REQUEST


@BOTH
@pytest.mark.parametrize(
    ("answer", "words"),
    [(WhoDecided.UNCLEAR, ""), (WhoDecided.OWNER, "by the owner"), (WhoDecided.NOT_OWNER, "")],
    ids=["unclear", "invented-words", "no-words"],
)
async def test_decide_a_removal_the_model_cannot_settle_hands_off(
    answer: WhoDecided, words: str, given: CallFacts
) -> None:
    decision = await decide(triage_with(reads(answer, words)), given)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


@BOTH
async def test_decide_an_unfamiliar_removal_with_no_model_hands_off(given: CallFacts) -> None:
    llm = ScriptedLLM()
    llm.expect_failure(ModelRole.TRIAGE, REMOVAL_PROMPT, RemovalReply, ModelUnavailable())

    decision = await decide(triage_with(llm), given)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


@pytest.mark.parametrize("reason", [None, " ", "Removed by a nightly cleanup job"])
async def test_decide_a_removal_with_nothing_unfamiliar_asks_no_model(reason: str | None) -> None:
    llm = ScriptedLLM()

    await decide(triage_with(llm, reason), WANTS_ACCESS)

    assert llm.calls == []


@pytest.mark.parametrize("answer", [WhoDecided.NOT_OWNER, WhoDecided.UNCLEAR])
async def test_decide_again_uses_the_same_reading_of_a_removal(answer: WhoDecided) -> None:
    """One answer all call, so a later turn cannot change what was decided."""
    llm = reads(answer)
    triage = triage_with(llm)
    await decide(triage, WANTS_ACCESS)

    await decide(triage, WANTS_ACCESS)

    assert len(llm.calls) == 1


async def test_decide_again_after_the_model_failed_asks_it_once_more() -> None:
    llm = ScriptedLLM()
    llm.expect_failure(ModelRole.TRIAGE, REMOVAL_PROMPT, RemovalReply, ModelUnavailable())
    llm.expect(
        ModelRole.TRIAGE,
        REMOVAL_PROMPT,
        RemovalReply(answer=WhoDecided.OWNER, words="tidied away"),
    )
    triage = triage_with(llm)
    await decide(triage, WANTS_ACCESS)

    decision = await decide(triage, WANTS_ACCESS)

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.NEW_REQUEST
