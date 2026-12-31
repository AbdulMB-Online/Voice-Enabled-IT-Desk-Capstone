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
    speech,
)

from deskagent.adapters.fake import ScriptedLLM
from deskagent.agents.caller_reading import PROMPT, CallerWords, NeedWords, ReadCaller
from deskagent.agents.conversation import Answer
from deskagent.agents.conversation_config import load_settings
from deskagent.contracts import (
    CallFacts,
    Detail,
    HeardKeypad,
    HeardReply,
    Location,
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


def with_agreed(slot: Slot, value: str) -> CallFacts:
    """One need with a detail the caller confirmed."""
    facts = put(facts_with_one_need(), slot, value, turn=1, need_number=1)
    detail = getattr(facts.needs[0], slot.value)
    confirmed = detail.model_copy(update={"status": DetailStatus.CONFIRMED})
    return facts.model_copy(
        update={"needs": (facts.needs[0].model_copy(update={slot.value: confirmed}),)}
    )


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


async def test_conversation_opening_statement_copied_around_withheld_words_is_kept() -> None:
    """Else the need would get the whole opening, with the other need's words in it."""
    said = "i need [withheld] access to the [withheld] and my password does not work any more"
    llm = model_says(need("i need access to the"), need("my password does not work any more"))

    facts = (await conversation(llm).open(CONTEXT, opening(said))).facts

    assert [each.statement for each in facts.needs] == [
        "i need access to the",
        "my password does not work any more",
    ]


async def test_conversation_opening_statement_is_not_taken_from_a_less_likely_guess() -> None:
    likely, unlikely = "i want to make a request", "i want a status update on my request"
    guesses = (heard(unlikely, 0.21), heard(likely, 0.93))

    facts = (await conversation(model_says(need(unlikely))).open(CONTEXT, opening(*guesses))).facts

    assert facts.needs[0].statement == likely


async def test_conversation_opening_statement_from_an_equally_likely_guess_is_kept() -> None:
    guesses = (heard("i want to make a request"), heard("i want an update"))

    facts = (
        await conversation(model_says(need("i want an update"))).open(CONTEXT, opening(*guesses))
    ).facts

    assert facts.needs[0].statement == "i want an update"


def long_speech(count: int) -> str:
    return " ".join(f"screen{n}" for n in range(count))


async def test_conversation_opening_symptom_longer_than_the_limit_is_not_recorded() -> None:
    text = long_speech(load_settings().maximum_detail_words + 1)

    facts = await conversation(model_says(need(text, symptom=text))).open(CONTEXT, opening(text))

    assert values(facts.facts) == {}


async def test_conversation_opening_symptom_as_long_as_the_limit_is_recorded() -> None:
    text = long_speech(load_settings().maximum_detail_words)

    facts = await conversation(model_says(need(text, symptom=text))).open(CONTEXT, opening(text))

    assert values(facts.facts) == {"symptom": text}


@pytest.mark.parametrize("error", [ModelUnavailable(), ModelRefused(), ReplyDidNotFit()])
async def test_conversation_opening_no_model_read_is_marked_degraded(error: PortError) -> None:
    assert (await conversation(model_fails(error)).open(CONTEXT, opening(ACCESS))).degraded


async def test_conversation_opening_a_model_read_is_not_degraded() -> None:
    assert not (
        await conversation(model_says(need(ACCESS))).open(CONTEXT, opening(ACCESS))
    ).degraded


async def test_conversation_reply_no_model_read_is_marked_degraded() -> None:
    understood = await conversation(model_fails(ModelUnavailable())).hear(
        CONTEXT, facts_with_one_need(), Slot.SCOPE, 1, reply("just me on larkspur glen")
    )

    assert understood.degraded


async def test_conversation_reply_that_needs_no_model_is_not_degraded() -> None:
    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, facts_with_one_need(), Slot.SCOPE, 1, reply("just me")
    )

    assert not understood.degraded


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


# "Staff Mail" is the only service with "mail" in its name.
ONLY_MAIL = "uh hi the mail"
MAIL_ALONE = {
    "found-no-need": lambda: model_says(),
    "unavailable": lambda: model_fails(ModelUnavailable()),
    "picked-the-word-out": lambda: model_says(need(ONLY_MAIL, service="mail")),
    "only-the-statement": lambda: model_says(need(ONLY_MAIL)),
}


@pytest.mark.parametrize("model", MAIL_ALONE)
async def test_conversation_opening_that_says_one_word_of_a_service_and_no_more_names_it(
    model: str,
) -> None:
    """It is only heard, so its whole name is read back before anything uses it."""
    facts = (await conversation(MAIL_ALONE[model]()).open(CONTEXT, opening(ONLY_MAIL))).facts

    assert facts.needs[0].service == Detail(value="SVC-2", status=DetailStatus.HEARD, turn=0)


@pytest.mark.parametrize(
    "said", ["the mail will not open", "hi i need the mail", "not the mail", "mail or workspaces"]
)
async def test_conversation_opening_with_more_than_a_word_of_a_service_names_none(
    said: str,
) -> None:
    facts = (await conversation(model_says()).open(CONTEXT, opening(said))).facts

    assert facts.needs[0].service is None


async def test_conversation_opening_with_a_detail_is_not_searched_for_a_lone_service() -> None:
    llm = model_says(
        need("the mail it four seven one two two", ticket_ref="it four seven one two two")
    )

    facts = (
        await conversation(llm).open(CONTEXT, opening("the mail it four seven one two two"))
    ).facts

    assert facts.needs[0].service is None


# A recognizer writes the "IT" of a ticket number as "it", and a model can take it for the word.


@pytest.mark.parametrize(
    ("said", "statement"),
    [
        ("add something to it four seven one double two", None),
        ("so read out it 4 7 1 2 2 in full", None),
        ("this is my mums phone whats on it four seven one two two", "whats on it"),
    ],
)
async def test_conversation_opening_ticket_number_the_model_missed_is_recorded(
    said: str, statement: str | None
) -> None:
    llm = model_says(need(statement or said))

    facts = (await conversation(llm).open(CONTEXT, opening(said))).facts

    assert values(facts) == {"ticket_ref": "IT-47122"}


@pytest.mark.parametrize(
    "said",
    [
        "add me to it four people need it",
        "my badge is broken call me on 47122",
        "it is not it four seven one two two",
        "is it four seven one two two or it four seven one two three",
    ],
)
async def test_conversation_opening_other_numbers_are_not_taken_for_a_ticket(said: str) -> None:
    facts = (await conversation(model_says(need(said))).open(CONTEXT, opening(said))).facts

    assert "ticket_ref" not in values(facts)


NO_NEED_READ = {
    "found-no-need": lambda: model_says(),
    "unavailable": lambda: model_fails(ModelUnavailable()),
    "refused": lambda: model_fails(ModelRefused()),
    "did-not-fit": lambda: model_fails(ReplyDidNotFit()),
}


@pytest.mark.parametrize("model", NO_NEED_READ)
async def test_conversation_opening_ticket_number_is_recorded_when_no_model_read_a_need(
    model: str,
) -> None:
    """The caller's words are kept as the need, and code can still find the number in them."""
    said = "this is my mums phone whats on it four seven one double two"

    facts = (await conversation(NO_NEED_READ[model]()).open(CONTEXT, opening(said))).facts

    assert values(facts) == {"ticket_ref": "IT-47122"}


@pytest.mark.parametrize("model", NO_NEED_READ)
async def test_conversation_opening_deadline_is_recorded_when_no_model_read_a_need(
    model: str,
) -> None:
    """It is only heard, so it is read back to the caller before anything uses it."""
    said = "id like the status of it four seven one double two it is needed by three pm"

    facts = (await conversation(NO_NEED_READ[model]()).open(CONTEXT, opening(said))).facts

    assert (values(facts), facts.needs[0].deadline.status) == (
        {"ticket_ref": "IT-47122", "deadline": "15:00"},
        DetailStatus.HEARD,
    )


@pytest.mark.parametrize("model", NO_NEED_READ)
async def test_conversation_opening_other_numbers_are_not_a_ticket_when_no_model_read_a_need(
    model: str,
) -> None:
    said = "my badge is broken call me on 47122"

    facts = (await conversation(NO_NEED_READ[model]()).open(CONTEXT, opening(said))).facts

    assert values(facts) == {}


async def test_conversation_opening_ticket_number_goes_to_the_need_that_names_it() -> None:
    access, status = "i need access to larkspur glen", "add a note to it four seven one two two"
    llm = model_says(need(access, resource="larkspur glen"), need(status))

    facts = (await conversation(llm).open(CONTEXT, opening(f"{access} and {status}"))).facts

    assert [values(facts, number).get("ticket_ref") for number in (1, 2)] == [None, "IT-47122"]


TICKET = "it four seven one two two"


async def test_conversation_opening_two_needs_that_name_one_ticket_are_one_need() -> None:
    """A ticket is one record, so its status and a note on it are one thing to do."""
    status, note = f"id like the status of {TICKET}", "and to leave a note on it by three pm"
    llm = model_says(
        need(status, ticket_ref=TICKET), need(note, ticket_ref=TICKET, deadline="by three pm")
    )

    facts = (await conversation(llm).open(CONTEXT, opening(f"{status} {note}"))).facts

    assert [values(facts, each.number) for each in facts.needs] == [
        {"ticket_ref": "IT-47122", "deadline": "15:00"}
    ]


async def test_conversation_opening_access_need_with_a_ticket_said_outside_it_is_two_needs() -> (
    None
):
    """The model put the number with the wrong need: its own words do not hold it."""
    access, rest = "i need read only access to larkspur glen", f"and i have more for {TICKET}"
    llm = model_says(
        need(access, resource="larkspur glen", access_level="read only", ticket_ref=TICKET)
    )

    facts = (await conversation(llm).open(CONTEXT, opening(f"{access} {rest}"))).facts

    assert [(each.statement, values(facts, each.number)) for each in facts.needs] == [
        (access, {"resource": "RES-1", "access_level": "read-only"}),
        (rest, {"ticket_ref": "IT-47122"}),
    ]


async def test_conversation_opening_access_need_that_names_its_ticket_stays_one_need() -> None:
    said = f"add read only access to larkspur glen to my request {TICKET}"
    llm = model_says(
        need(said, resource="larkspur glen", access_level="read only", ticket_ref=TICKET)
    )

    facts = (await conversation(llm).open(CONTEXT, opening(said))).facts

    assert [values(facts, each.number) for each in facts.needs] == [
        {"resource": "RES-1", "access_level": "read-only", "ticket_ref": "IT-47122"}
    ]


@pytest.mark.parametrize("said", [(), ("",)])
async def test_conversation_opening_silence_gives_no_need(said: tuple[str, ...]) -> None:
    facts = (await conversation(ScriptedLLM()).open(CONTEXT, opening(*said))).facts

    assert facts.needs == ()


async def test_conversation_opening_request_split_by_a_pause_is_one_need() -> None:
    llm = model_says(need(ACCESS, resource="larkspur glen", access_level="read only"))
    pieces = ("i need read only access to", "larkspur glen by three pm")

    facts = (await conversation(llm).open(CONTEXT, opening_of(*pieces))).facts

    assert [(each.statement, values(facts)) for each in facts.needs] == [
        (ACCESS, {"resource": "RES-1", "access_level": "read-only"})
    ]


async def test_conversation_opening_in_pieces_is_one_question() -> None:
    llm = model_says(need("mail is down"))

    await conversation(llm).open(CONTEXT, opening_of("hello", "mail is down"))

    assert [call.data for call in llm.calls] == [
        ReadCaller(asked=None, guesses=(heard("hello mail is down"),))
    ]


async def test_conversation_opening_greeting_is_not_a_need() -> None:
    llm = model_says(need(ACCESS))

    facts = (await conversation(llm).open(CONTEXT, opening_of("hello", ACCESS))).facts

    assert [each.statement for each in facts.needs] == [ACCESS]


async def test_conversation_opening_two_needs_in_two_pieces_stay_apart() -> None:
    llm = model_says(need(ACCESS), need("mail is down"))

    facts = (await conversation(llm).open(CONTEXT, opening_of(ACCESS, "mail is down"))).facts

    assert [each.statement for each in facts.needs] == [ACCESS, "mail is down"]


async def test_conversation_opening_without_a_model_is_one_need() -> None:
    llm = model_fails(ModelUnavailable())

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


async def test_conversation_workspace_named_for_a_service_corrects_the_agreed_one() -> None:
    before = with_agreed(Slot.RESOURCE, "RES-2")

    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, before, Slot.SERVICE, 1, reply("larkspur glen")
    )

    assert values(understood.facts) == {"resource": "RES-1", "service": "SVC-1"}


async def test_conversation_model_words_correct_the_agreed_workspace() -> None:
    before = with_agreed(Slot.RESOURCE, "RES-2")
    text = "just me on larkspur glen"

    understood = await conversation(model_says(need(text, service="larkspur glen"))).hear(
        CONTEXT, before, Slot.SCOPE, 1, reply(text)
    )

    assert values(understood.facts) == {"resource": "RES-1", "service": "SVC-1", "scope": 1}


async def test_conversation_building_copied_without_the_other_site_is_not_recorded() -> None:
    text = "im at corrievale in potter house and mail is down"

    facts = (
        await conversation(model_says(need("mail is down"), location="potter house")).open(
            CONTEXT, opening(text)
        )
    ).facts

    assert facts.location is None


async def test_conversation_usual_site_does_not_block_the_building_the_model_copied() -> None:
    text = "mail is down im normally at corrievale but today im in potter house"

    understood = await conversation(model_says(need("mail is down"), location="potter house")).open(
        CONTEXT, opening(text)
    )

    assert understood.facts.location is not None


def with_details(**said: object) -> CallFacts:
    facts = facts_with_one_need()
    for name, value in said.items():
        facts = put(facts, Slot(name), value, turn=1, need_number=1)
    return facts


async def after_the_number(before: CallFacts, more: str, **said: str) -> CallFacts:
    """The facts once the caller gave their employee number and said more about a problem."""
    text = f"e one zero zero zero one and {more}"
    llm = model_says(need(more, **said), employee_id="e one zero zero zero one")
    heard_so_far = await conversation(llm).hear(
        CONTEXT, before, Slot.EMPLOYEE_ID, None, reply(text)
    )
    return heard_so_far.facts


@pytest.mark.parametrize(
    ("known", "more", "said"),
    [
        (
            {"resource": "RES-1", "symptom": "it freezes"},
            "larkspur glen is still freezing",
            {"resource": "larkspur glen", "symptom": "still freezing"},
        ),
        ({"service": "SVC-2"}, "staff mail is down", {"service": "staff mail"}),
        ({"service": "SVC-1"}, "larkspur glen is down", {"resource": "larkspur glen"}),
        ({"resource": "RES-1"}, "project workspaces is down", {"service": "project workspaces"}),
    ],
)
async def test_conversation_known_problem_said_again_is_not_a_new_need(
    known: dict[str, object], more: str, said: dict[str, str]
) -> None:
    assert len((await after_the_number(with_details(**known), more, **said)).needs) == 1


@pytest.mark.parametrize(
    ("known", "more", "said"),
    [
        ({"resource": "RES-1"}, "juniper lane is down", {"resource": "juniper lane"}),
        (
            {"resource": "RES-1", "symptom": "it freezes"},
            "read only on larkspur glen",
            {"resource": "larkspur glen", "access_level": "read only"},
        ),
        (
            {"resource": "RES-1", "ticket_ref": "IT-4471"},
            "larkspur glen four nine six three",
            {"resource": "larkspur glen", "ticket_ref": "four nine six three"},
        ),
    ],
)
async def test_conversation_different_problem_beside_a_call_answer_is_a_new_need(
    known: dict[str, object], more: str, said: dict[str, str]
) -> None:
    assert len((await after_the_number(with_details(**known), more, **said)).needs) == 2


async def test_conversation_known_problem_said_again_adds_what_was_missing() -> None:
    before = with_details(resource="RES-1", symptom="it freezes")
    more = "larkspur glen still freezing by three pm"

    facts = await after_the_number(
        before, more, resource="larkspur glen", symptom="still freezing", deadline="by three pm"
    )

    assert values(facts) == {"resource": "RES-1", "symptom": "it freezes", "deadline": "15:00"}


async def test_conversation_known_problem_said_again_corrects_an_agreed_detail() -> None:
    before = put(with_agreed(Slot.DEADLINE, "17:00"), Slot.RESOURCE, "RES-1", turn=1, need_number=1)
    text = "e one zero zero zero one and larkspur glen by three pm"
    llm = model_says(need(text, resource="larkspur glen", deadline="by three pm"))

    understood = await conversation(llm).hear(CONTEXT, before, Slot.EMPLOYEE_ID, None, reply(text))

    assert values(understood.facts) == {"resource": "RES-1", "deadline": "15:00"}


async def test_conversation_deadline_on_the_weekday_of_the_call_is_recorded() -> None:
    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, facts_with_one_need(), Slot.DEADLINE, 1, reply("by three pm this monday")
    )

    assert values(understood.facts) == {"deadline": "15:00"}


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


async def test_conversation_unread_answer_about_the_call_is_not_a_new_need() -> None:
    text = "uh i left my badge at home"

    understood = await conversation(model_says(need(text))).hear(
        CONTEXT, facts_with_one_need(), Slot.EMPLOYEE_ID, None, reply(text)
    )

    assert len(understood.facts.needs) == 1


@pytest.mark.parametrize(
    ("slot", "misheard", "text"),
    [
        (Slot.PRINCIPAL, "E10002", "its my own"),
        (Slot.DEADLINE, "15:00", "no deadline"),
        (Slot.TICKET_REF, "IT-1048", "no i dont have one"),
    ],
)
async def test_conversation_answer_that_there_is_none_clears_what_was_misheard(
    slot: Slot, misheard: str, text: str
) -> None:
    before = put(facts_with_one_need(), slot, misheard, turn=0, need_number=1)

    understood = await conversation(ScriptedLLM()).hear(CONTEXT, before, slot, 1, reply(text))

    assert (understood.answer, values(understood.facts)) == (Answer.NOTHING_TO_RECORD, {})


async def test_conversation_symptom_already_given_is_not_cleared() -> None:
    before = put(facts_with_one_need(), Slot.SYMPTOM, "it freezes", turn=0, need_number=1)

    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, before, Slot.SYMPTOM, 1, reply("like i said")
    )

    assert understood.facts == before


@pytest.mark.parametrize(
    ("slot", "agreed", "text", "answer", "after"),
    [
        (Slot.RESOURCE, "RES-2", "larkspur glen", Answer.RECORDED, {"resource": "RES-1"}),
        (Slot.PRINCIPAL, "E10002", "its my own", Answer.NOTHING_TO_RECORD, {}),
    ],
)
async def test_conversation_answer_replaces_the_agreed_detail(
    slot: Slot, agreed: str, text: str, answer: Answer, after: dict[str, object]
) -> None:
    before = with_agreed(slot, agreed)

    understood = await conversation(ScriptedLLM()).hear(CONTEXT, before, slot, 1, reply(text))

    assert (understood.answer, values(understood.facts)) == (answer, after)


async def test_conversation_corrected_name_brings_its_own_runners_up() -> None:
    talk = conversation(ScriptedLLM())

    await talk.hear(
        CONTEXT, with_agreed(Slot.RESOURCE, "RES-1"), Slot.RESOURCE, 1, reply("juniper plane")
    )

    assert [match.key for match in talk.runners_up(Slot.RESOURCE, 1)] == ["RES-2"]


async def test_conversation_model_cannot_drop_the_word_that_made_it_unclear() -> None:
    text = "some time after three pm"

    understood = await conversation(model_says(need(text, deadline="three pm"))).hear(
        CONTEXT, facts_with_one_need(), Slot.DEADLINE, 1, reply(text)
    )

    assert (understood.answer, values(understood.facts)) == (Answer.ASK_AGAIN, {})


async def test_conversation_model_cannot_settle_a_yes_and_no() -> None:
    text = "yes well no"

    understood = await conversation(model_says(need(text, worked_before="yes"))).hear(
        CONTEXT, facts_with_one_need(), Slot.WORKED_BEFORE, 1, reply(text)
    )

    assert understood.answer is Answer.ASK_AGAIN


async def test_conversation_model_words_correct_the_agreed_answer() -> None:
    text = "larkspur glen and juniper lane"

    understood = await conversation(model_says(need(text, resource="larkspur glen"))).hear(
        CONTEXT, with_agreed(Slot.RESOURCE, "RES-2"), Slot.RESOURCE, 1, reply(text)
    )

    assert (understood.answer, values(understood.facts)) == (Answer.RECORDED, {"resource": "RES-1"})


async def test_conversation_model_does_not_replace_what_code_read() -> None:
    text = "me and three others for larkspur glen"

    understood = await conversation(
        model_says(need(text, scope="three others for larkspur glen", resource="larkspur glen"))
    ).hear(CONTEXT, facts_with_one_need(), Slot.SCOPE, 1, reply(text))

    assert values(understood.facts) == {"scope": 4, "resource": "RES-1"}


def two_utterances(first: str, second: str) -> HeardReply:
    return HeardReply(turn=2, events=(speech(first), speech(second)))


async def test_conversation_new_problem_after_the_answer_is_its_own_need() -> None:
    llm = model_says(need("staff mail is down", service="staff mail", symptom="is down"))

    understood = await conversation(llm).hear(
        CONTEXT,
        facts_with_one_need(),
        Slot.RESOURCE,
        1,
        two_utterances("larkspur glen", "also staff mail is down"),
    )

    assert (values(understood.facts), values(understood.facts, 2)) == (
        {"resource": "RES-1"},
        {"service": "SVC-2", "symptom": "is down"},
    )


@pytest.mark.parametrize(
    "said",
    [
        {"resource": "larkspur glen", "symptom": "freezes"},
        {"service": "project workspaces", "symptom": "freezes"},
        {"symptom": "freezes"},
    ],
)
async def test_conversation_more_about_the_same_need_stays_with_it(said: dict[str, str]) -> None:
    text = "the larkspur glen in project workspaces freezes"

    understood = await conversation(model_says(need(text, **said))).hear(
        CONTEXT, facts_with_one_need(), Slot.RESOURCE, 1, two_utterances("larkspur glen", text)
    )

    assert len(understood.facts.needs) == 1


async def test_conversation_need_with_nothing_named_yet_takes_the_first_one() -> None:
    text = "staff mail is down"

    understood = await conversation(
        model_says(need(text, service="staff mail", symptom="is down"))
    ).hear(CONTEXT, facts_with_one_need(), Slot.DEADLINE, 1, reply(text))

    assert len(understood.facts.needs) == 1


async def test_conversation_device_words_of_every_utterance_are_passed_on() -> None:
    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT,
        facts_with_one_need(),
        Slot.DEVICE,
        1,
        two_utterances("its the northbay fifteen", "thanks"),
    )

    assert understood.said == "its the northbay fifteen thanks"


async def test_conversation_runners_up_for_the_call_do_not_depend_on_the_need() -> None:
    talk = conversation(ScriptedLLM())
    await talk.hear(CONTEXT, facts_with_one_need(), Slot.LOCATION, 1, reply("potter house"))

    assert [match.key for match in talk.runners_up(Slot.LOCATION, None)] == ["BLD-2"]


async def test_conversation_new_problem_beside_the_answer_is_its_own_need() -> None:
    llm = model_says(need("also staff mail is down", service="staff mail", symptom="is down"))

    understood = await conversation(llm).hear(
        CONTEXT,
        facts_with_one_need(),
        Slot.RESOURCE,
        1,
        reply("larkspur glen and also staff mail is down"),
    )

    assert (values(understood.facts), values(understood.facts, 2)) == (
        {"resource": "RES-1"},
        {"service": "SVC-2", "symptom": "is down"},
    )


async def test_conversation_symptom_of_a_rejected_name_is_not_a_new_need() -> None:
    text = "larkspur glen freezes"
    llm = model_says(need(text, resource="larkspur glen", symptom="freezes"))

    understood = await conversation(llm).hear(
        CONTEXT, with_agreed(Slot.RESOURCE, "RES-2"), Slot.RESOURCE, 1, reply(text)
    )

    assert len(understood.facts.needs) == 1


async def test_conversation_request_beside_an_employee_number_is_added() -> None:
    request = "i also want to check on my request"

    understood = await conversation(model_says(need(request))).hear(
        CONTEXT,
        facts_with_one_need(),
        Slot.EMPLOYEE_ID,
        None,
        reply(f"e one zero zero zero one and {request}"),
    )

    assert [each.statement for each in understood.facts.needs][1:] == [request]


async def test_conversation_model_cannot_use_a_less_likely_guess_against_a_likelier_one() -> None:
    guesses = reply(heard("not red only", 0.8), heard("got read only", 0.5))

    understood = await conversation(
        model_says(need("got read only", access_level="read only"))
    ).hear(CONTEXT, facts_with_one_need(), Slot.ACCESS_LEVEL, 1, guesses)

    assert (understood.answer, values(understood.facts)) == (Answer.ASK_AGAIN, {})


async def test_conversation_new_workspace_replaces_a_heard_service_that_does_not_fit() -> None:
    before = put(facts_with_one_need(), Slot.SERVICE, "SVC-2", turn=1, need_number=1)

    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, before, Slot.RESOURCE, 1, reply("larkspur glen")
    )

    assert values(understood.facts) == {"resource": "RES-1", "service": "SVC-1"}


async def test_conversation_new_workspace_replaces_an_agreed_service_that_does_not_fit() -> None:
    before = with_agreed(Slot.SERVICE, "SVC-2")

    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, before, Slot.RESOURCE, 1, reply("larkspur glen")
    )

    assert values(understood.facts) == {"resource": "RES-1", "service": "SVC-1"}


async def test_conversation_correction_of_another_detail_is_recorded_beside_the_answer() -> None:
    text = "just me on larkspur glen"

    understood = await conversation(model_says(need(text, resource="larkspur glen"))).hear(
        CONTEXT, with_agreed(Slot.RESOURCE, "RES-2"), Slot.SCOPE, 1, reply(text)
    )

    assert values(understood.facts) == {"resource": "RES-1", "scope": 1}


async def test_conversation_request_in_the_same_sentence_as_the_number_is_kept() -> None:
    text = "one zero zero zero one and i want to know whats happening with my request"

    understood = await conversation(model_says(need(text))).hear(
        CONTEXT, facts_with_one_need(), Slot.EMPLOYEE_ID, None, reply(text)
    )

    assert len(understood.facts.needs) == 2


async def test_conversation_new_service_drops_an_agreed_workspace_that_does_not_fit() -> None:
    before = with_agreed(Slot.RESOURCE, "RES-1")

    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, before, Slot.SERVICE, 1, reply("staff mail")
    )

    assert values(understood.facts) == {"service": "SVC-2"}


async def test_conversation_new_service_drops_a_heard_workspace_that_does_not_fit() -> None:
    before = put(facts_with_one_need(), Slot.RESOURCE, "RES-1", turn=1, need_number=1)

    understood = await conversation(ScriptedLLM()).hear(
        CONTEXT, before, Slot.SERVICE, 1, reply("staff mail")
    )

    assert values(understood.facts) == {"service": "SVC-2"}


async def test_conversation_another_site_replaces_a_building_and_its_agreed_site() -> None:
    site = Location.model_validate({"site_id": "SITE-1"})
    facts = put(facts_with_one_need(), Slot.LOCATION, site, turn=1, need_number=None)
    assert facts.location is not None
    agreed = facts.location.model_copy(update={"status": DetailStatus.CONFIRMED})
    facts = facts.model_copy(update={"location": agreed})
    talk = conversation(ScriptedLLM())
    building = await talk.hear(CONTEXT, facts, Slot.LOCATION, None, reply("potter house"))

    later = await talk.hear(CONTEXT, building.facts, Slot.LOCATION, None, reply("corrievale"))

    place = later.facts.location
    assert place and place.value == Location.model_validate({"site_id": "SITE-2"})


# Asking again


UNCLEAR = "the thing upstairs"


async def test_conversation_unclear_reply_only_says_so_however_often() -> None:
    llm = ScriptedLLM()
    for _ in range(3):
        llm.expect(ModelRole.CONVERSATION, PROMPT, CallerWords())
    talk, facts = conversation(llm), facts_with_one_need()

    answers = [
        (await talk.hear(CONTEXT, facts, Slot.RESOURCE, 1, reply(UNCLEAR))).answer for _ in range(3)
    ]

    assert answers == [Answer.ASK_AGAIN] * 3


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


@pytest.mark.parametrize(
    ("text", "said", "after"),
    [
        (
            "its staff mail not juniper lane",
            {"service": "staff mail", "resource": "juniper lane"},
            {"service": "SVC-2"},
        ),
        (
            "its juniper lane not staff mail",
            {"service": "staff mail", "resource": "juniper lane"},
            {"resource": "RES-2", "service": "SVC-1"},
        ),
    ],
)
async def test_conversation_name_ruled_out_does_not_leave_a_mismatch(
    text: str, said: dict[str, str], after: dict[str, object]
) -> None:
    before = with_details(resource="RES-1", service="SVC-1")
    if "resource" in after:
        before = with_details(service="SVC-2")

    understood = await conversation(model_says(need(text, **said))).hear(
        CONTEXT, before, Slot.SCOPE, 1, reply(text)
    )

    assert values(understood.facts) == after


@pytest.mark.parametrize(
    "problem", ["my screen keeps going blank", "the printer stopped working", "it crashes a lot"]
)
async def test_conversation_problem_without_details_beside_a_location_is_kept(
    problem: str,
) -> None:
    text = f"potter house and {problem}"
    llm = model_says(need(text), location="potter house")

    understood = await conversation(llm).hear(
        CONTEXT, facts_with_one_need(), Slot.LOCATION, None, reply(text)
    )

    assert [each.statement for each in understood.facts.needs][1:] == [text]


async def after_the_place(known: str, problem: str, **said: str) -> int:
    """How many needs there are after a location, said with a problem."""
    model = model_says(need(problem, **said), location="potter house")
    understood = await conversation(model).hear(
        CONTEXT,
        facts_with_one_need(known),
        Slot.LOCATION,
        None,
        reply(f"potter house and {problem}"),
    )
    return len(understood.facts.needs)


@pytest.mark.parametrize(
    ("known", "again"),
    [
        ("my laptop keeps freezing", "my laptop keeps freezing"),
        ("the laptop freezes when i open mail", "my laptop keeps freezing"),
        ("it is freezing", "my laptop keeps freezing"),
        ("my laptop keeps freezing", "my laptop is still not working"),
        ("my laptop keeps freezing", "my laptop is still broken"),
        ("my laptop keeps freezing", "it still keeps failing"),
        ("my laptop keeps freezing", "potter house and my laptop keeps freezing"),
    ],
)
async def test_conversation_known_problem_beside_a_location_is_not_a_new_need(
    known: str, again: str
) -> None:
    assert await after_the_place(known, again) == 1


async def test_conversation_known_problem_with_its_symptom_beside_a_location_is_not_new() -> None:
    known = "my laptop keeps freezing"

    assert await after_the_place(known, known, symptom="keeps freezing") == 1


@pytest.mark.parametrize(
    "other",
    [
        "campus air keeps dropping",
        "my laptop keeps crashing",
        "my laptop screen is not working",
        "my laptop mic is broken",
        "my laptop cannot print",
        "access keeps failing",
        "the service keeps failing",
        "the printer is broken",
    ],
)
async def test_conversation_other_problem_beside_a_location_is_a_new_need(other: str) -> None:
    assert await after_the_place("my laptop keeps freezing", other) == 2


async def test_conversation_broken_device_not_mentioned_before_is_a_new_need() -> None:
    assert await after_the_place("campus air keeps dropping", "my laptop is broken") == 2


async def test_conversation_known_problem_said_again_with_its_service_keeps_the_service() -> None:
    words = "staff mail keeps dropping"
    model = model_says(need(words, service="staff mail"), location="potter house")
    understood = await conversation(model).hear(
        CONTEXT,
        facts_with_one_need(words),
        Slot.LOCATION,
        None,
        reply(f"potter house and {words}"),
    )

    assert any(each.service is not None for each in understood.facts.needs)


async def test_conversation_trouble_beside_a_location_is_kept_when_no_need_is_known() -> None:
    nothing_yet = facts_with_one_need().model_copy(update={"needs": ()})
    model = model_says(need("it keeps failing"), location="potter house")
    understood = await conversation(model).hear(
        CONTEXT, nothing_yet, Slot.LOCATION, None, reply("potter house and it keeps failing")
    )

    assert len(understood.facts.needs) == 1


@pytest.mark.parametrize(
    ("known", "other"),
    [
        ("i need access to larkspur glen", "it is down"),
        ("i need access to larkspur glen", "it is broken"),
        ("i need access to larkspur glen", "access keeps failing"),
        ("i cannot get access to larkspur glen", "it is down"),
        ("i need a new laptop", "my laptop is broken"),
        ("i would like the campus air workspace", "it is down"),
        ("i need a dock for my laptop", "my laptop fails to dock"),
        ("my laptop keeps freezing when i open mail", "mail keeps failing"),
        ("when i open mail my laptop keeps freezing", "mail keeps failing"),
        ("my laptop will not open mail", "mail keeps failing"),
        ("mail on my laptop keeps crashing", "my laptop is broken"),
        ("campus air keeps freezing", "my laptop keeps freezing"),
        ("my desktop keeps freezing", "my laptop keeps freezing"),
        ("my laptop keeps freezing when i open mail", "my laptop keeps freezing and mail is down"),
    ],
)
async def test_conversation_problem_that_only_shares_words_with_a_known_need_is_new(
    known: str, other: str
) -> None:
    assert await after_the_place(known, other) == 2


@pytest.mark.parametrize(
    ("known", "again"),
    [
        ("campus air keeps dropping", "campus air keeps dropping"),
        ("hello its dana my laptop keeps freezing", "my laptop keeps freezing"),
        (
            "my laptop keeps freezing when i open mail",
            "my laptop keeps freezing when i open mail",
        ),
    ],
)
async def test_conversation_known_problem_in_its_own_words_is_not_new(
    known: str, again: str
) -> None:
    assert await after_the_place(known, again) == 1


async def test_conversation_vague_trouble_beside_a_request_and_a_problem_is_a_new_need() -> None:
    """ "It" may be either of them."""
    both = facts_with_one_need("my laptop keeps freezing")
    request = facts_with_one_need("i need access to larkspur glen").needs[0]
    both = both.model_copy(
        update={"needs": (*both.needs, request.model_copy(update={"number": 2}))}
    )
    model = model_says(need("it is down"), location="potter house")
    understood = await conversation(model).hear(
        CONTEXT, both, Slot.LOCATION, None, reply("potter house and it is down")
    )

    assert len(understood.facts.needs) == 3


@pytest.mark.parametrize(
    ("said", "theirs", "scope"),
    [
        ("two beside me have exactly the same thing", "exactly the same thing", "two beside me"),
        ("two others have lost it too so its three of us", "lost it too", "its three of us"),
    ],
)
async def test_correct_who_else_has_it_does_not_replace_the_symptom(
    said: str, theirs: str, scope: str
) -> None:
    before = put(facts_with_one_need(), Slot.SYMPTOM, "no sound", turn=0, need_number=1)
    llm = model_says(need(said, symptom=theirs, scope=scope))

    after = await conversation(llm).correct(CONTEXT, before, (Slot.SCOPE,), 1, reply(said))

    assert [each.symptom and each.symptom.value for each in after.needs] == ["no sound"]


async def test_correct_another_symptom_with_no_head_count_replaces_the_first() -> None:
    before = put(facts_with_one_need(), Slot.SYMPTOM, "no sound", turn=0, need_number=1)
    said = "sorry i meant the picture freezes"
    llm = model_says(need(said, symptom="the picture freezes"))

    after = await conversation(llm).correct(CONTEXT, before, (Slot.SCOPE,), 1, reply(said))

    assert [each.symptom and each.symptom.value for each in after.needs] == ["the picture freezes"]


async def test_open_two_problems_each_keep_their_own_head_count() -> None:
    first, second = "its four of us", "that one is only me"
    text = f"staff mail is slow {first} and my screen flickers and {second}"
    llm = model_says(
        need(f"staff mail is slow {first}", service="staff mail", symptom="slow", scope=first),
        need(f"my screen flickers and {second}", symptom="my screen flickers", scope=second),
    )

    facts = (await conversation(llm).open(CONTEXT, opening(text))).facts

    assert [each.scope and each.scope.value for each in facts.needs] == [4, 1]
