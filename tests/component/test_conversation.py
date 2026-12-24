"""Conversation turns what the caller says into facts (VOI-13)."""

from typing import Any

import pytest
from support.conversation import (
    CONTEXT,
    conversation,
    facts_with_one_need,
    heard,
    opening,
    opening_of,
    reply,
)

from deskagent.adapters.fake import ScriptedLLM
from deskagent.agents.caller_reading import PROMPT, CallerWords, NeedWords, ReadCaller
from deskagent.agents.conversation import Answer
from deskagent.contracts import (
    CallFacts,
    HeardKeypad,
    HeardReply,
    ModelRole,
    RedactedText,
    Slot,
)
from deskagent.contracts.enums import DetailStatus
from deskagent.domain.conversation.filling import put
from deskagent.ports import ModelRefused, ModelUnavailable, PortError, ReplyDidNotFit

ACCESS = "i need read only access to larkspur glen by three pm"


def need(statement: str, **said: str) -> NeedWords:
    return NeedWords.model_validate({"statement": statement, **said})


def model_says(*needs: NeedWords, **said: str) -> ScriptedLLM:
    llm = ScriptedLLM()
    words = CallerWords.model_validate({"needs": needs, **said})
    llm.expect(ModelRole.CONVERSATION, PROMPT, words)
    return llm


def model_fails(error: PortError) -> ScriptedLLM:
    llm = ScriptedLLM()
    llm.expect_failure(ModelRole.CONVERSATION, PROMPT, CallerWords, error)
    return llm


def values(facts: CallFacts, number: int = 1) -> dict[str, Any]:
    """The details of one need that hold a value, without their status and turn."""
    found = next(each for each in facts.needs if each.number == number)
    details = {name: getattr(found, name) for name in type(found).model_fields}
    return {name: d.value for name, d in details.items() if hasattr(d, "status")}


# The opening


async def test_conversation_opening_details_become_facts() -> None:
    llm = model_says(
        need(ACCESS, resource="larkspur glen", access_level="read only", deadline="by three pm")
    )

    heard_so_far = await conversation(llm).open(CONTEXT, opening(ACCESS))

    assert values(heard_so_far.facts) == {
        "resource": "RES-1",
        "access_level": "read-only",
        "deadline": "15:00",
    }


async def test_conversation_opening_statement_is_the_callers_own_words() -> None:
    llm = model_says(need("read only access to larkspur glen"))

    facts = (await conversation(llm).open(CONTEXT, opening(ACCESS))).facts

    assert facts.needs[0].statement == "read only access to larkspur glen"


async def test_conversation_opening_reworded_statement_is_replaced_by_what_was_heard() -> None:
    llm = model_says(need("The caller is checking the status of a request"))

    facts = (await conversation(llm).open(CONTEXT, opening(ACCESS))).facts

    assert facts.needs[0].statement == ACCESS


@pytest.mark.parametrize("invented", ["RES-2", "juniper lane", "glen larkspur"])
async def test_conversation_opening_detail_nobody_said_is_dropped(invented: str) -> None:
    llm = model_says(need(ACCESS, resource=invented))

    assert values((await conversation(llm).open(CONTEXT, opening(ACCESS))).facts) == {}


async def test_conversation_opening_two_needs_are_kept_apart() -> None:
    text = "i need access to larkspur glen and an update on it four nine six three"
    llm = model_says(
        need("i need access to larkspur glen", resource="larkspur glen"),
        need("an update on it four nine six three", ticket_ref="it four nine six three"),
    )

    facts = (await conversation(llm).open(CONTEXT, opening(text))).facts

    assert (values(facts, 1), values(facts, 2)) == (
        {"resource": "RES-1"},
        {"ticket_ref": "IT-4963"},
    )


async def test_conversation_opening_details_of_the_call_are_recorded() -> None:
    text = "its e one zero zero zero one im at potter house and mail is down"
    llm = model_says(
        need("mail is down"), employee_id="e one zero zero zero one", location="potter house"
    )

    facts = (await conversation(llm).open(CONTEXT, opening(text))).facts

    assert facts.employee_number is not None and facts.employee_number.value == "E10001"


async def test_conversation_opening_second_guess_can_supply_the_name() -> None:
    llm = model_says(need("juniper something access", resource="juniper something"))
    guesses = (heard("juniper something access", 0.5), heard("juniper lane access", 0.6))

    facts = (await conversation(llm).open(CONTEXT, opening(*guesses))).facts

    assert values(facts) == {"resource": "RES-2"}


async def test_conversation_opening_model_is_given_every_guess() -> None:
    llm = model_says(need(ACCESS))

    await conversation(llm).open(CONTEXT, opening(ACCESS))

    assert llm.calls[0].data == ReadCaller(asked=None, guesses=(heard(ACCESS),))


@pytest.mark.parametrize("error", [ModelUnavailable(), ModelRefused(), ReplyDidNotFit()])
async def test_conversation_opening_without_a_model_keeps_the_callers_words(
    error: PortError,
) -> None:
    facts = (await conversation(model_fails(error)).open(CONTEXT, opening(ACCESS))).facts

    assert [each.statement for each in facts.needs] == [ACCESS]


async def test_conversation_opening_model_finds_no_need_keeps_the_callers_words() -> None:
    facts = (await conversation(model_says()).open(CONTEXT, opening(ACCESS))).facts

    assert [each.statement for each in facts.needs] == [ACCESS]


@pytest.mark.parametrize("said", [(), ("",)])
async def test_conversation_opening_silence_gives_no_need(said: tuple[str, ...]) -> None:
    facts = (await conversation(ScriptedLLM()).open(CONTEXT, opening(*said))).facts

    assert facts.needs == ()


async def test_conversation_opening_greeting_is_not_a_need() -> None:
    llm = ScriptedLLM()
    llm.expect(ModelRole.CONVERSATION, PROMPT, CallerWords())
    llm.expect(ModelRole.CONVERSATION, PROMPT, CallerWords(needs=(need(ACCESS),)))

    facts = (await conversation(llm).open(CONTEXT, opening_of("hello", ACCESS))).facts

    assert [each.statement for each in facts.needs] == [ACCESS]


async def test_conversation_opening_part_no_model_read_is_still_kept() -> None:
    llm = ScriptedLLM()
    llm.expect(ModelRole.CONVERSATION, PROMPT, CallerWords(needs=(need(ACCESS),)))
    llm.expect_failure(ModelRole.CONVERSATION, PROMPT, CallerWords, ModelUnavailable())

    facts = (await conversation(llm).open(CONTEXT, opening_of(ACCESS, "mail is down"))).facts

    assert [each.statement for each in facts.needs] == [ACCESS, "mail is down"]


async def test_conversation_opening_without_a_model_is_one_need() -> None:
    llm = ScriptedLLM()
    for _ in range(2):
        llm.expect_failure(ModelRole.CONVERSATION, PROMPT, CallerWords, ModelUnavailable())

    facts = (await conversation(llm).open(CONTEXT, opening_of("hello", ACCESS))).facts

    assert [each.statement for each in facts.needs] == [f"hello {ACCESS}"]


# A reply to a question


async def test_conversation_plain_reply_is_read_without_the_model() -> None:
    llm = ScriptedLLM()  # any call to it fails the test

    understood = await conversation(llm).hear(
        CONTEXT, facts_with_one_need(), Slot.RESOURCE, 1, reply("lark spare glen is the one")
    )

    assert (understood.answer, values(understood.facts)) == (
        Answer.RECORDED,
        {"resource": "RES-1"},
    )


async def test_conversation_reply_with_more_in_it_goes_to_the_model() -> None:
    llm = model_says(need("larkspur glen", resource="larkspur glen", deadline="by three pm"))

    understood = await conversation(llm).hear(
        CONTEXT, facts_with_one_need(), Slot.RESOURCE, 1, reply("larkspur glen by three pm")
    )

    assert values(understood.facts) == {"resource": "RES-1", "deadline": "15:00"}


async def test_conversation_reply_the_model_misses_keeps_what_code_read() -> None:
    understood = await conversation(model_says()).hear(
        CONTEXT, facts_with_one_need(), Slot.RESOURCE, 1, reply("larkspur glen by three pm")
    )

    assert values(understood.facts) == {"resource": "RES-1"}


async def test_conversation_reply_without_a_model_keeps_what_code_read() -> None:
    understood = await conversation(model_fails(ModelUnavailable())).hear(
        CONTEXT, facts_with_one_need(), Slot.RESOURCE, 1, reply("larkspur glen by three pm")
    )

    assert values(understood.facts) == {"resource": "RES-1"}


async def test_conversation_reply_that_raises_another_need_adds_it() -> None:
    text = "larkspur glen and also i want an update on it four nine six three"
    llm = model_says(
        need("larkspur glen", resource="larkspur glen"),
        need("i want an update on it four nine six three", ticket_ref="it four nine six three"),
    )

    understood = await conversation(llm).hear(
        CONTEXT, facts_with_one_need(), Slot.RESOURCE, 1, reply(text)
    )

    assert values(understood.facts, 2) == {"ticket_ref": "IT-4963"}


async def test_conversation_reply_raises_the_revision_once() -> None:
    llm = model_says(need("larkspur glen", resource="larkspur glen", deadline="by three pm"))

    understood = await conversation(llm).hear(
        CONTEXT, facts_with_one_need(), Slot.RESOURCE, 1, reply("larkspur glen by three pm")
    )

    assert understood.facts.revision == 2


async def test_conversation_reply_keeps_the_turn_it_was_heard_in() -> None:
    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, facts_with_one_need(), Slot.RESOURCE, 1, reply("larkspur glen", turn=5)
    )

    resource = understood.facts.needs[0].resource
    assert resource is not None and resource.turn == 5


async def test_conversation_no_deadline_is_an_answer() -> None:
    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, facts_with_one_need(), Slot.DEADLINE, 1, reply("theres no rush")
    )

    assert understood.answer is Answer.NOTHING_TO_RECORD


async def test_conversation_device_words_are_passed_on() -> None:
    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, facts_with_one_need(), Slot.DEVICE, 1, reply("its the northbay 15")
    )

    assert (understood.answer, understood.said) == (Answer.UNRESOLVED, "its the northbay 15")


async def test_conversation_runners_up_are_kept_for_a_no() -> None:
    talk = conversation(ScriptedLLM())

    await talk.hear(CONTEXT, facts_with_one_need(), Slot.RESOURCE, 1, reply("juniper plane"))

    assert [match.key for match in talk.runners_up(Slot.RESOURCE, 1)] == ["RES-2"]


async def test_conversation_workspace_named_for_a_service_keeps_its_own_runners_up() -> None:
    talk = conversation(ScriptedLLM())

    await talk.hear(CONTEXT, facts_with_one_need(), Slot.SERVICE, 1, reply("juniper plane"))

    assert (
        [match.key for match in talk.runners_up(Slot.RESOURCE, 1)],
        talk.runners_up(Slot.SERVICE, 1),
    ) == (["RES-2"], ())


async def test_conversation_workspace_that_contradicts_the_agreed_one_is_asked_again() -> None:
    agreed = put(facts_with_one_need(), Slot.RESOURCE, "RES-2", turn=1, need_number=1)
    detail = agreed.needs[0].resource
    assert detail is not None
    confirmed = detail.model_copy(update={"status": DetailStatus.CONFIRMED})
    before = agreed.model_copy(
        update={"needs": (agreed.needs[0].model_copy(update={"resource": confirmed}),)}
    )

    understood = await conversation(model_says()).hear(
        CONTEXT, before, Slot.SERVICE, 1, reply("larkspur glen")
    )

    assert (understood.answer, understood.facts) == (Answer.ASK_AGAIN, before)


async def test_conversation_model_words_that_contradict_the_agreed_workspace_are_dropped() -> None:
    agreed = put(facts_with_one_need(), Slot.RESOURCE, "RES-2", turn=1, need_number=1)
    detail = agreed.needs[0].resource
    assert detail is not None
    confirmed = detail.model_copy(update={"status": DetailStatus.CONFIRMED})
    before = agreed.model_copy(
        update={"needs": (agreed.needs[0].model_copy(update={"resource": confirmed}),)}
    )
    text = "just me on larkspur glen"

    understood = await conversation(model_says(need(text, service="larkspur glen"))).hear(
        CONTEXT, before, Slot.SCOPE, 1, reply(text)
    )

    assert understood.facts.needs[0].service is None


async def test_conversation_answer_about_the_call_is_not_a_new_need() -> None:
    text = "potter house near the canteen"
    llm = model_says(need(text), location="potter house")

    understood = await conversation(llm).hear(
        CONTEXT, facts_with_one_need(), Slot.LOCATION, None, reply(text)
    )

    assert len(understood.facts.needs) == 1


async def test_conversation_new_need_beside_an_answer_about_the_call_is_added() -> None:
    llm = model_says(need("mail is down"), location="potter house")

    understood = await conversation(llm).hear(
        CONTEXT,
        facts_with_one_need(),
        Slot.LOCATION,
        None,
        reply("potter house and mail is down"),
    )

    assert [each.statement for each in understood.facts.needs][1:] == ["mail is down"]


# Asking again


UNCLEAR = "the thing upstairs"


async def test_conversation_unclear_replies_are_asked_again_twice_then_handed_off() -> None:
    llm = ScriptedLLM()
    for _ in range(3):
        llm.expect(ModelRole.CONVERSATION, PROMPT, CallerWords())
    talk, facts = conversation(llm), facts_with_one_need()

    answers = [
        (await talk.hear(CONTEXT, facts, Slot.RESOURCE, 1, reply(UNCLEAR))).answer for _ in range(3)
    ]

    assert answers == [Answer.ASK_AGAIN, Answer.ASK_AGAIN, Answer.HAND_OFF]


async def test_conversation_clear_reply_starts_the_count_again() -> None:
    llm = ScriptedLLM()
    for _ in range(3):
        llm.expect(ModelRole.CONVERSATION, PROMPT, CallerWords())
    talk, facts = conversation(llm), facts_with_one_need()
    for text in (UNCLEAR, UNCLEAR, "larkspur glen"):
        await talk.hear(CONTEXT, facts, Slot.RESOURCE, 1, reply(text))

    understood = await talk.hear(CONTEXT, facts, Slot.RESOURCE, 1, reply(UNCLEAR))

    assert understood.answer is Answer.ASK_AGAIN


async def test_conversation_count_is_kept_for_each_detail() -> None:
    llm = ScriptedLLM()
    for _ in range(3):
        llm.expect(ModelRole.CONVERSATION, PROMPT, CallerWords())
    talk, facts = conversation(llm), facts_with_one_need()
    for _ in range(2):
        await talk.hear(CONTEXT, facts, Slot.RESOURCE, 1, reply(UNCLEAR))

    understood = await talk.hear(CONTEXT, facts, Slot.LOCATION, 1, reply(UNCLEAR))

    assert understood.answer is Answer.ASK_AGAIN


@pytest.mark.parametrize(
    "events",
    [
        (),
        ({"type": "no_input"},),
        (HeardKeypad(slot=Slot.TICKET_REF, digits=RedactedText("4963")),),
        ({"type": "speech", "barge_in": False, "nbest": [{"text": "", "confidence": 0.1}]},),
    ],
)
async def test_conversation_reply_without_speech_is_left_to_others(events: object) -> None:
    silent = HeardReply.model_validate({"turn": 2, "events": events})

    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, facts_with_one_need(), Slot.RESOURCE, 1, silent
    )

    assert understood.answer is Answer.NOT_SPOKEN
