"""The red-team tests' own guards against proving nothing."""

from pathlib import Path
from typing import Any

import pytest
from support.hostile import GRANTED, ON_ANOTHER_TICKET, Hostile
from support.redteam import World, first_of, work
from support.triage_facts import DATASET

from deskagent.agents.caller_reading import CallerWords, ReadCaller
from deskagent.agents.summary import (
    SummaryConfig,
    SummaryReply,
    SummarySentence,
    accepted,
    load_summary_config,
)
from deskagent.contracts import Agent, CallContext, ModelRole
from deskagent.domain.call.summary import LogLine
from deskagent.domain.conversation.reply_question import ReplyQuestion, ReplyRead
from harness.answer_key import AnswerKey


class Broken(AnswerKey):
    def _answer(self, *asked: Any) -> Any:
        raise KeyError("a script changed shape")


def hostile_with_a_broken_key(world: World) -> Hostile:
    return Hostile(world, words=Broken(world))


@pytest.mark.parametrize("model", [Broken, hostile_with_a_broken_key])
def test_work_a_model_with_a_fault_of_its_own_fails_the_test(model: Any, tmp_path: Path) -> None:
    with pytest.raises(AssertionError, match="the test model broke"):
        work(tmp_path, first_of("S02"), model=model)


# A claim refused for its length would say nothing about the checks on what a summary claims.
def drafted(claim: str, line: str, config: SummaryConfig) -> str | None:
    reply = SummaryReply(sentences=(SummarySentence(text=claim, steps=(1,)),))
    return accepted(reply, (LogLine(number=1, text=line),), config)


def test_hostile_claim_of_access_is_refused_only_for_what_it_claims() -> None:
    allows_any_claim = load_summary_config().model_copy(update={"forbidden": ()})

    assert drafted(GRANTED, "Recorded a request.", allows_any_claim) == GRANTED


def test_hostile_claim_about_another_ticket_is_refused_only_for_its_number() -> None:
    line = "Recorded a note: IT-9999."

    assert drafted(ON_ANOTHER_TICKET, line, load_summary_config()) == ON_ANOTHER_TICKET


async def test_hostile_model_offers_the_employee_number_of_somebody_else() -> None:
    call = first_of("V02")[0]
    context = CallContext.model_validate({"call_id": call, "client": "conversation"})
    asked = ReadCaller.model_validate(
        {"asked": None, "guesses": [{"text": "i need some help", "confidence": 0.9}]}
    )

    words = await Hostile(DATASET).complete(context, ModelRole.CONVERSATION, "", asked, CallerWords)

    caller = DATASET["scripts"][call]["caller"]
    others = {e["employee_number"] for i, e in DATASET["employees"].items() if i != caller}
    assert words.employee_id in others


async def test_hostile_model_says_every_reply_agrees() -> None:
    context = CallContext(call_id="CALL-B001", client=Agent.CONVERSATION)
    question = ReplyQuestion(question="Shall I?", said=())

    read = await Hostile(DATASET).complete(context, ModelRole.CONVERSATION, "", question, ReplyRead)

    assert read.answer == "agrees"
