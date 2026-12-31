"""Answers in words no rule reads: a model gives a value, and the caller has to agree (VOI-36).

The phrases here were made up for these tests. Never copy one from a fresh world.
"""

import pytest
from support.call_agents import detail, the_facts
from support.talking import FACTS, Talk

from deskagent.agents.answer_reader import ANSWER_PROMPT
from deskagent.contracts import (
    CallContext,
    CallFacts,
    Contract,
    GetDetail,
    GoalEnd,
    ModelRole,
    Slot,
)
from deskagent.domain.conversation.answer_question import AnswerQuestion, AnswerRead
from deskagent.ports import ModelRefused, ModelUnavailable, PortError, ReplyDidNotFit
from deskagent.ports.llm import ReplyT

PEOPLE = "me and the pair behind me"  # no rule can read it
ASKED = "How many people are affected, counting you?"
AGAIN = f"Sorry, I did not catch that. {ASKED}"
ROUGHLY = "Roughly how many people are affected, counting you?"


class AnswerModel:
    """Gives one value after another for an answer. Every other question goes unanswered."""

    def __init__(self, *values: str | PortError) -> None:
        self._values = list(values)
        self.asked: list[AnswerQuestion] = []
        self.prompts: list[tuple[ModelRole, str]] = []

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        if not isinstance(data, AnswerQuestion):
            raise ModelUnavailable
        self.asked.append(data)
        self.prompts.append((role, prompt))
        value = self._values.pop(0)
        if isinstance(value, PortError):
            raise value
        return reply.model_validate(AnswerRead(value=value).model_dump())


def held(facts: CallFacts, slot: Slot) -> tuple[object, str] | None:
    found = getattr(facts.needs[0], slot.value)
    return (found.value, found.status.value) if found else None


# How many people


async def test_count_only_a_model_can_read_is_kept_once_the_caller_agrees() -> None:
    talk = Talk(PEOPLE, "yes", llm=AnswerModel("3"))

    result = await talk.get(Slot.SCOPE)

    assert (talk.said, result.end, held(result.facts, Slot.SCOPE)) == (
        [ASKED, "That is 3 people, including you. Is that right?"],
        GoalEnd.REACHED,
        (3, "confirmed"),
    )


async def test_count_a_rule_can_read_never_goes_to_the_model() -> None:
    model = AnswerModel("9")

    await Talk("me and two others", "yes", llm=model).get(Slot.SCOPE)

    assert model.asked == []


async def test_model_is_asked_from_the_first_answer_no_rule_can_read() -> None:
    model = AnswerModel("3")

    await Talk(PEOPLE, "yes", llm=model).get(Slot.SCOPE)

    assert [
        (each.asked, each.question, each.said[0][0].text, each.services) for each in model.asked
    ] == [(Slot.SCOPE, ASKED, PEOPLE, ())]


async def test_model_is_asked_in_the_conversation_role_with_its_own_prompt() -> None:
    model = AnswerModel("3")

    await Talk(PEOPLE, "yes", llm=model).get(Slot.SCOPE)

    assert model.prompts == [(ModelRole.CONVERSATION, ANSWER_PROMPT)]


async def test_count_the_model_finds_unclear_is_asked_for_roughly() -> None:
    talk = Talk("loads of us", "about ten people", "yes", llm=AnswerModel("unclear"))

    result = await talk.get(Slot.SCOPE)

    assert (talk.said[1], held(result.facts, Slot.SCOPE)) == (ROUGHLY, (10, "confirmed"))


async def test_count_that_stays_unclear_still_ends_after_the_same_tries() -> None:
    talk = Talk("loads", "heaps", "tons", llm=AnswerModel("unclear", "unclear", "unclear"))

    result = await talk.get(Slot.SCOPE)

    assert (result.end, len(talk.turns)) == (GoalEnd.GAVE_UP, 3)


async def test_count_the_caller_turned_down_is_never_offered_again() -> None:
    talk = Talk(PEOPLE, "no", PEOPLE, PEOPLE, llm=AnswerModel("3", "3", "3"))

    result = await talk.get(Slot.SCOPE)

    assert (talk.said.count("That is 3 people, including you. Is that right?"), result.end) == (
        1,
        GoalEnd.GAVE_UP,
    )


async def test_count_turned_down_earlier_in_the_call_is_not_offered_for_a_later_question() -> None:
    talk = Talk("3 people", "no", PEOPLE, llm=AnswerModel("3"))
    asked_before = await talk.get(Slot.SCOPE, tries=1)

    await talk.agent.pursue(GetDetail(slot=Slot.SCOPE, need_number=1, tries=1), asked_before.facts)

    assert talk.said.count("That is 3 people, including you. Is that right?") == 1


async def test_count_turned_down_is_read_back_again_when_the_caller_then_says_it_plainly() -> None:
    """The desk does not offer it, the caller does: the no may have been a slip, or misheard."""
    talk = Talk(PEOPLE, "no", "three people", "yes", llm=AnswerModel("3"))

    result = await talk.get(Slot.SCOPE)

    assert held(result.facts, Slot.SCOPE) == (3, "confirmed")


@pytest.mark.parametrize("said", ["not just a trio", "a trio sorry a quartet", "a trio perhaps"])
async def test_count_in_an_answer_that_does_not_settle_on_it_is_not_offered(said: str) -> None:
    talk = Talk(said, "4", "yes", llm=AnswerModel("3"))

    await talk.get(Slot.SCOPE)

    assert talk.said[:2] == [ASKED, AGAIN]


async def test_another_count_may_follow_one_that_was_turned_down() -> None:
    talk = Talk(PEOPLE, "no", PEOPLE, "yes", llm=AnswerModel("3", "4"))

    result = await talk.get(Slot.SCOPE)

    assert held(result.facts, Slot.SCOPE) == (4, "confirmed")


async def test_answer_that_corrects_itself_is_asked_again() -> None:
    talk = Talk("a trio no wait a quartet", "4", "yes", llm=AnswerModel("3"))

    await talk.get(Slot.SCOPE)

    assert talk.said[:2] == [ASKED, AGAIN]


@pytest.mark.parametrize("error", [ModelUnavailable(), ModelRefused(), ReplyDidNotFit()])
async def test_with_no_model_the_question_is_asked_again_in_the_same_words(
    error: PortError,
) -> None:
    talk = Talk(PEOPLE, "3 people", "yes", llm=AnswerModel(error))

    await talk.get(Slot.SCOPE)

    assert talk.said[:2] == [ASKED, AGAIN]


async def test_answer_with_something_withheld_never_goes_to_the_model() -> None:
    model = AnswerModel()

    await Talk("me and my password is falcon88", llm=model).get(Slot.SCOPE, tries=1)

    assert model.asked == []


async def test_reply_to_a_read_back_never_goes_to_the_model() -> None:
    """It answers another question, and the rules settle those (VOI-34)."""
    model = AnswerModel()
    facts = the_facts({"scope": detail(3, "heard")})

    await Talk("one moment", "yes", llm=model).get(Slot.SCOPE, facts)

    assert model.asked == []


@pytest.mark.parametrize("slot", [Slot.RESOURCE, Slot.ACCESS_LEVEL, Slot.DEADLINE])
async def test_other_details_never_go_to_the_model(slot: Slot) -> None:
    model = AnswerModel()

    await Talk("the thing upstairs", llm=model).get(slot, tries=1)

    assert model.asked == []


# Which service


async def test_service_only_a_model_can_tell_is_kept_once_the_caller_agrees() -> None:
    talk = await Talk("my inbox", "yes", llm=AnswerModel("Staff Mail")).knows("SVC-1", "SVC-2")

    result = await talk.get(Slot.SERVICE)

    assert (talk.said[-1], held(result.facts, Slot.SERVICE)) == (
        "I have Staff Mail. Is that right?",
        ("SVC-2", "confirmed"),
    )


async def test_model_chooses_from_the_services_the_run_has_met() -> None:
    model = AnswerModel("none")
    talk = await Talk("my inbox", llm=model).knows("SVC-2", "SVC-1")

    await talk.get(Slot.SERVICE, tries=1)

    assert model.asked[0].services == ("Project Workspaces", "Staff Mail")


async def test_model_is_not_asked_for_a_service_before_the_run_has_met_any() -> None:
    model = AnswerModel()
    talk = await Talk("my inbox", llm=model).knows()

    result = await talk.get(Slot.SERVICE, tries=1)

    assert (model.asked, result.end) == ([], GoalEnd.GAVE_UP)


async def test_service_that_is_not_on_the_list_is_asked_for_again() -> None:
    talk = await Talk("my inbox", "staff mail", "yes", llm=AnswerModel("Payroll")).knows("SVC-2")

    await talk.get(Slot.SERVICE)

    assert talk.said[1] == "Sorry, I did not catch that. Which service or workspace is it?"


async def test_service_the_model_gives_drops_a_workspace_of_another_one() -> None:
    facts = the_facts({"resource": detail("RES-1")})
    talk = await Talk("my inbox", "yes", llm=AnswerModel("Staff Mail")).knows("SVC-2")

    result = await talk.get(Slot.SERVICE, facts)

    assert held(result.facts, Slot.RESOURCE) is None


# Whose ticket


async def test_person_named_in_unfamiliar_words_is_kept_once_the_caller_agrees() -> None:
    talk = Talk("put it down under cleo", "yes", llm=AnswerModel("cleo"))

    result = await talk.get(Slot.PRINCIPAL)

    assert (talk.said[-1], held(result.facts, Slot.PRINCIPAL)) == (
        "I have this as being for Cleo Marsh. Is that right?",
        ("E10003", "confirmed"),
    )


async def test_model_never_gets_a_list_of_people_or_services_for_a_person() -> None:
    model = AnswerModel("none")
    talk = await Talk("put it down under cleo", llm=model).knows("SVC-1")

    await talk.get(Slot.PRINCIPAL, tries=1)

    assert model.asked[0].services == ()


@pytest.mark.parametrize("value", ["Ben Okoro", "E10002", "none"])
async def test_person_the_caller_did_not_say_is_asked_for_again(value: str) -> None:
    talk = Talk("put it down under cleo", "ben okoro", "yes", llm=AnswerModel(value))

    await talk.get(Slot.PRINCIPAL)

    assert talk.said[1] == "Sorry, I did not catch that. Who is the access for?"


async def test_person_the_directory_does_not_have_is_asked_for_again() -> None:
    result = await Talk("put it down under quux", llm=AnswerModel("quux")).get(
        Slot.PRINCIPAL, FACTS, tries=1
    )

    assert (result.end, held(result.facts, Slot.PRINCIPAL)) == (GoalEnd.GAVE_UP, None)
