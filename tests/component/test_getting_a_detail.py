"""Conversation asks for a detail, reads it back, and takes corrections (VOI-14)."""

import pytest
from pydantic import SecretStr
from support.call_agents import detail, the_facts
from support.gateway import blocked, speech
from support.talking import FACTS, Talk

from deskagent.adapters.fake import ScriptedLLM
from deskagent.agents.caller_reading import PROMPT, CallerWords, NeedWords
from deskagent.contracts import (
    AccessLevel,
    BlockReason,
    CallFacts,
    Detail,
    DetailStatus,
    GoalEnd,
    HangupEvent,
    KeypadEvent,
    Location,
    ModelRole,
    OfferChannelTurn,
    RedactedText,
    Slot,
    Unresolved,
)
from deskagent.contracts.goals import SLOTS_OF_THE_CALL


async def test_detail_that_is_asked_for_and_agreed_to_is_confirmed() -> None:
    result = await Talk("larch field", "yes that's right").get(Slot.RESOURCE)

    assert (result.end, result.facts.needs[0].resource.model_dump()) == (
        GoalEnd.REACHED,
        {**detail("RES-1"), "turn": 1},
    )


HEARD_LARCH = the_facts({"resource": detail("RES-1", "heard")})


async def test_detail_heard_earlier_is_read_back_without_asking_for_it() -> None:
    talk = Talk("yes")

    await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert talk.said == ["I have the Larch Field workspace. Is that right?"]


async def test_correction_replaces_the_detail_and_is_read_back() -> None:
    """What this ticket is for: the corrected detail replaces the old one and is confirmed."""
    talk = Talk("no it's juniper lane", "yes")

    result = await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert (result.end, result.facts.needs[0].resource.value, talk.said[-1]) == (
        GoalEnd.REACHED,
        "RES-2",
        "I have the Juniper Lane workspace. Is that right?",
    )


async def test_unclear_answers_are_asked_for_as_often_as_the_goal_allows() -> None:
    talk = Talk("the thing upstairs", "you know the one", "the big one")

    result = await talk.get(Slot.RESOURCE, tries=2)

    assert (result.end, len(talk.turns)) == (GoalEnd.GAVE_UP, 2)


async def test_unclear_answer_is_asked_again_with_an_apology() -> None:
    talk = Talk("the thing upstairs", "larch field", "yes")

    await talk.get(Slot.RESOURCE)

    assert talk.said[1] == "Sorry, I did not catch that. Which workspace is it?"


async def test_unclear_answer_to_a_read_back_is_asked_for_a_yes_or_no() -> None:
    talk = Talk("um hang on", "yes")

    await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert talk.said[1] == "Please say yes or no. I have the Larch Field workspace. Is that right?"


async def test_yes_said_over_the_read_back_is_asked_again() -> None:
    """The caller had not heard the question to its end."""
    talk = Talk(speech("yes", barge_in=True), "yes")

    await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert len(talk.turns) == 2


async def test_correction_said_over_the_read_back_is_taken() -> None:
    talk = Talk(speech("no juniper lane", barge_in=True), "yes")

    result = await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert result.facts.needs[0].resource.value == "RES-2"


async def test_value_turned_down_is_dropped_and_asked_for_again() -> None:
    talk = Talk("no that's wrong", "juniper lane", "yes")

    await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert talk.said[1] == "Sorry, I did not catch that. Which workspace is it?"


async def test_last_value_turned_down_is_not_left_in_the_facts() -> None:
    result = await Talk("no").get(Slot.RESOURCE, HEARD_LARCH, tries=1)

    assert (result.end, result.facts.needs[0].resource) == (GoalEnd.GAVE_UP, None)


async def test_plain_no_to_a_name_offers_the_closest_other_one() -> None:
    talk = Talk("juniper lane", "no", "yes")

    result = await talk.get(Slot.RESOURCE)

    assert (talk.said[-1], result.end, result.facts.needs[0].resource.value) == (
        "Did you mean Juniper Plane?",
        GoalEnd.REACHED,
        "RES-3",
    )


async def test_other_match_is_offered_only_once() -> None:
    talk = Talk("juniper lane", "no", "no", "juniper lane", "no", "the big one")

    await talk.get(Slot.RESOURCE, tries=4)

    assert talk.said.count("Did you mean Juniper Plane?") == 1


async def test_third_match_is_not_offered() -> None:
    talk = Talk("juniper lane", "no", "no", "larch field", "yes")

    await talk.get(Slot.RESOURCE, tries=4)

    assert "Did you mean Juniper Vane?" not in talk.said


async def test_name_already_refused_is_not_offered_as_the_other_match() -> None:
    talk = Talk("juniper lane", "no juniper plane", "no", "larch field", "yes")

    await talk.get(Slot.RESOURCE, tries=4)

    assert "Did you mean Juniper Lane?" not in talk.said


SITE = {"site_id": "SITE-1"}


@pytest.mark.parametrize(
    ("slot", "facts", "value", "words"),
    [
        (Slot.SERVICE, {"service": "SVC-1"}, "Project Workspaces", "I have Project Workspaces."),
        (Slot.LOCATION, {"location": SITE}, "Harbor Point", "I have you at Harbor Point today."),
        (
            Slot.LOCATION,
            {"location": {**SITE, "building_id": "BLD-1"}},
            "North Tower",
            "I have you at North Tower today.",
        ),
        (
            Slot.EMPLOYEE_ID,
            {"employee_number": "E10002"},
            "E10002",
            "I have employee number E10002.",
        ),
        (Slot.TICKET_REF, {"ticket_ref": "IT-1001"}, "IT-1001", "I have ticket IT-1001."),
        # The service is told the person's ID. Its callers know a colleague by ID or by name,
        # and not always by their employee number.
        (
            Slot.PRINCIPAL,
            {"principal": "E10002"},
            "EMP-1002",
            "I have this as being for Ben Okoro.",
        ),
        (Slot.ACCESS_LEVEL, {"access_level": "read-only"}, "read-only", "I have read only access."),
        (Slot.SCOPE, {"scope": 3}, "3", "That is 3 people, including you."),
        (Slot.SCOPE, {"scope": 1}, "1", "That is only you."),
        (Slot.DEADLINE, {"deadline": "16:30"}, "16:30", "You need this by 4:30 pm."),
    ],
)
async def test_each_detail_is_read_back_as_a_person_would_say_it(
    slot: Slot, facts: dict[str, object], value: str, words: str
) -> None:
    held = {name: detail(each, "heard") for name, each in facts.items()}
    of_the_call = slot in SLOTS_OF_THE_CALL
    talk = Talk("yes")

    await talk.get(slot, the_facts({}, **held) if of_the_call else the_facts(held))

    assert [(turn.value, turn.say) for turn in talk.turns] == [(value, f"{words} Is that right?")]


async def test_plain_no_to_a_building_offers_the_closest_other_one() -> None:
    result = await Talk("north tower", "no", "yes").get(Slot.LOCATION)

    place = result.facts.location
    assert place and place.value.building_id == "BLD-2"


async def test_building_already_refused_is_not_offered_as_the_other_match() -> None:
    talk = Talk("north tower", "no north power", "no", "harbor point", "yes")

    await talk.get(Slot.LOCATION, tries=4)

    assert "Did you mean North Tower?" not in talk.said


KEYPAD = "Please key in the ticket number on your phone, then wait."


async def test_number_that_was_not_understood_is_asked_for_on_the_keypad() -> None:
    talk = Talk("it's the big one", keyed(Slot.TICKET_REF, "1001"))

    await talk.get(Slot.TICKET_REF)

    assert talk.turns[1] == OfferChannelTurn(channel="keypad", slot=Slot.TICKET_REF, say=KEYPAD)


def keyed(slot: Slot, digits: str) -> KeypadEvent:
    return KeypadEvent(slot=slot, digits=SecretStr(digits))


async def test_keyed_number_is_used_without_a_read_back() -> None:
    talk = Talk("it's the big one", keyed(Slot.TICKET_REF, "1001"))

    result = await talk.get(Slot.TICKET_REF)

    assert (result.end, result.facts.needs[0].ticket_ref) == (
        GoalEnd.REACHED,
        Detail(value="IT-1001", status=DetailStatus.KEYED, turn=2),
    )


async def test_number_keyed_at_a_spoken_question_is_taken() -> None:
    result = await Talk(keyed(Slot.TICKET_REF, "1001")).get(Slot.TICKET_REF)

    assert result.facts.needs[0].ticket_ref.value == "IT-1001"


@pytest.mark.parametrize("digits", ["99999", "12"])
async def test_keyed_employee_number_that_nobody_has_is_asked_for_again(digits: str) -> None:
    """Identity is asked only once, so a mistyped number would leave the caller unverified."""
    talk = Talk(keyed(Slot.EMPLOYEE_ID, digits), keyed(Slot.EMPLOYEE_ID, "10002"))

    result = await talk.get(Slot.EMPLOYEE_ID)

    assert result.facts.employee_number == Detail(value="E10002", status=DetailStatus.KEYED, turn=2)


async def test_number_keyed_instead_of_a_yes_is_taken() -> None:
    talk = Talk("one zero zero one", keyed(Slot.TICKET_REF, "1001"), "yes")

    result = await talk.get(Slot.TICKET_REF)

    assert result.facts.needs[0].ticket_ref == Detail(
        value="IT-1001", status=DetailStatus.KEYED, turn=2
    )


async def test_plain_no_to_a_number_offers_the_keypad() -> None:
    talk = Talk("one zero zero one", "no", keyed(Slot.TICKET_REF, "1002"))

    await talk.get(Slot.TICKET_REF)

    assert [turn.act for turn in talk.turns] == ["ask", "confirm", "offer_channel"]


async def test_caller_who_cannot_use_the_keypad_goes_on_by_voice_without_losing_a_try() -> None:
    talk = Talk("the big one", "i cant do that", "one zero zero one", "yes")

    result = await talk.get(Slot.TICKET_REF, tries=2)

    assert ([turn.act for turn in talk.turns], result.end) == (
        ["ask", "offer_channel", "ask", "confirm"],
        GoalEnd.REACHED,
    )


@pytest.mark.parametrize("number", ["one zero zero two", "seven seven seven seven"])
async def test_ticket_that_may_not_be_read_back_gets_the_same_words_whatever_the_reason(
    number: str,
) -> None:
    """IT-1002 belongs to somebody else, and the other one does not exist."""
    talk = Talk(number, keyed(Slot.TICKET_REF, "1001"))

    await talk.get(Slot.TICKET_REF)

    assert talk.said == ["What is the ticket number?", KEYPAD]


@pytest.mark.parametrize(
    ("number", "ticket"),
    [("one zero zero two", "IT-1002"), ("seven seven seven seven", "IT-7777")],
    ids=["somebody else's", "missing"],
)
async def test_ticket_that_may_not_be_read_back_goes_to_triage_when_given_twice(
    number: str, ticket: str
) -> None:
    """DESK-AUTH-2026 section 6 is Triage's to apply. Nobody agreed to the number, so it stays
    only heard."""
    talk = Talk(number, number)

    result = await talk.get(Slot.TICKET_REF)

    assert (result.end, result.unresolved, result.facts.needs[0].ticket_ref) == (
        GoalEnd.UNRESOLVED,
        Unresolved(slot=Slot.TICKET_REF, said=RedactedText(ticket)),
        Detail(value=ticket, status=DetailStatus.HEARD, turn=2),
    )


async def test_ticket_in_the_opening_counts_as_given_once() -> None:
    heard = the_facts({"ticket_ref": detail("IT-1002", "heard")})

    result = await Talk("one zero zero two").get(Slot.TICKET_REF, heard)

    assert result.end is GoalEnd.UNRESOLVED


async def test_ticket_said_twice_in_one_reply_counts_as_given_once() -> None:
    talk = Talk("one zero zero two one zero zero two", keyed(Slot.TICKET_REF, "1001"))

    await talk.get(Slot.TICKET_REF)

    assert talk.said == ["What is the ticket number?", KEYPAD]


async def test_two_different_tickets_that_may_not_be_read_back_do_not_go_to_triage() -> None:
    talk = Talk("one zero zero two", "seven seven seven seven")

    result = await talk.get(Slot.TICKET_REF, tries=2)

    assert result.end is GoalEnd.GAVE_UP


async def test_ticket_given_twice_by_a_caller_not_verified_does_not_go_to_triage() -> None:
    talk = Talk("one zero zero two", "one zero zero two", call="CALL-PUSH")

    result = await talk.get(Slot.TICKET_REF, tries=2)

    assert result.end is GoalEnd.GAVE_UP


async def test_ticket_of_a_caller_not_verified_yet_is_asked_for_on_the_keypad() -> None:
    talk = Talk("one zero zero one", keyed(Slot.TICKET_REF, "1001"), call="CALL-PUSH")

    result = await talk.get(Slot.TICKET_REF)

    assert (result.end, talk.said[1]) == (GoalEnd.REACHED, KEYPAD)


async def test_keyed_ticket_goes_to_triage_whoever_it_belongs_to() -> None:
    result = await Talk(keyed(Slot.TICKET_REF, "1002")).get(Slot.TICKET_REF)

    assert (result.end, result.facts.needs[0].ticket_ref.value) == (GoalEnd.REACHED, "IT-1002")


@pytest.mark.parametrize("facts", [FACTS, HEARD_LARCH], ids=["asked", "read back"])
async def test_caller_who_hangs_up_ends_the_goal(facts: CallFacts) -> None:
    talk = Talk(HangupEvent())

    result = await talk.get(Slot.RESOURCE, facts)

    assert (result.end, len(talk.turns)) == (GoalEnd.HUNG_UP, 1)


async def test_caller_who_says_there_is_none_is_not_asked_again() -> None:
    talk = Talk("no there's no deadline")

    result = await talk.get(Slot.DEADLINE)

    assert (result.end, len(talk.turns)) == (GoalEnd.REACHED, 1)


async def test_detail_the_caller_says_there_is_none_of_is_removed() -> None:
    heard = the_facts({"deadline": detail("16:30", "heard")})

    result = await Talk("there's no deadline").get(Slot.DEADLINE, heard)

    assert (result.end, result.facts.needs[0].deadline) == (GoalEnd.REACHED, None)


@pytest.mark.parametrize(
    ("slot", "said", "value"),
    [
        (Slot.SYMPTOM, "it freezes when i save", "it freezes when i save"),
        (Slot.WORKED_BEFORE, "yes it worked yesterday", True),
    ],
)
async def test_what_the_caller_describes_is_not_read_back(
    slot: Slot, said: str, value: object
) -> None:
    talk = Talk(said)

    result = await talk.get(slot)

    found = getattr(result.facts.needs[0], slot.value)
    assert (result.end, found and found.value, len(talk.turns)) == (GoalEnd.REACHED, value, 1)


async def test_device_is_passed_on_in_the_callers_words() -> None:
    """Devices are private records, which Conversation may not look up."""
    result = await Talk("my old laptop").get(Slot.DEVICE)

    assert (result.end, result.unresolved) == (
        GoalEnd.UNRESOLVED,
        Unresolved(slot=Slot.DEVICE, said=RedactedText("my old laptop")),
    )


@pytest.mark.parametrize("facts", [FACTS, HEARD_LARCH], ids=["asked", "read back"])
async def test_something_else_said_instead_of_an_answer_goes_back_to_triage(
    facts: CallFacts,
) -> None:
    said = "actually its for contributor access"
    words = CallerWords(needs=(NeedWords(statement=said, access_level="contributor"),))
    llm = ScriptedLLM()
    llm.expect(ModelRole.CONVERSATION, PROMPT, words)

    result = await Talk(said, llm=llm).get(Slot.RESOURCE, facts)

    assert (result.end, result.facts.needs[0].access_level.value) == (
        GoalEnd.CHANGED,
        AccessLevel.CONTRIBUTOR,
    )


@pytest.mark.parametrize("said", ["no that's not the right one", "hang on that's a different one"])
async def test_value_that_is_not_the_right_one_is_dropped(said: str) -> None:
    talk = Talk(said, "larch field", "yes")

    await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert talk.turns[1].act == "ask"


async def test_yes_that_says_the_name_again_is_a_yes() -> None:
    talk = Talk("yes the larch field workspace")

    assert (await talk.get(Slot.RESOURCE, HEARD_LARCH)).end is GoalEnd.REACHED


async def test_yes_with_another_time_is_a_correction() -> None:
    heard = the_facts({"deadline": detail("16:30", "heard")})
    talk = Talk("yes five thirty pm", "yes")

    result = await talk.get(Slot.DEADLINE, heard)

    assert result.facts.needs[0].deadline.value == "17:30"


async def test_values_heard_and_turned_down_leave_the_facts_as_they_were() -> None:
    """A higher revision would tell the orchestrator that something was learned."""
    result = await Talk("larch field", "no").get(Slot.RESOURCE, tries=1)

    assert result.facts == FACTS.model_copy(update={"call_id": result.facts.call_id})


async def test_new_facts_have_a_higher_revision() -> None:
    result = await Talk("yes").get(Slot.RESOURCE, HEARD_LARCH)

    assert result.facts.revision == HEARD_LARCH.revision + 1


async def test_plain_no_to_a_site_offers_the_closest_other_one() -> None:
    result = await Talk("harbor point", "no", "yes").get(Slot.LOCATION)

    place = result.facts.location
    assert place and place.value == Location(site_id="SITE-2")


async def test_number_that_may_be_a_secret_stops_the_goal() -> None:
    """Asking for it on the keypad would only collect it again."""
    talk = Talk()
    talk.world.caller.opens_with(talk.world.call_id, speech("my code is 286951"))
    heard = the_facts({"ticket_ref": detail("IT-286951", "heard")})

    assert await blocked(talk.get(Slot.TICKET_REF, heard)) is BlockReason.SUSPECTED_SECRET


async def test_caller_without_the_ticket_number_is_not_pressed_for_it() -> None:
    """Triage cannot go on without it, so asking Triage again would only ask the caller again."""
    talk = Talk("i don't have one")

    result = await talk.get(Slot.TICKET_REF)

    assert (result.end, len(talk.turns)) == (GoalEnd.GAVE_UP, 1)


async def test_agreed_employee_number_is_not_asked_about_again() -> None:
    talk = Talk()

    result = await talk.get(Slot.EMPLOYEE_ID, the_facts({}, employee_number=detail("E10002")))

    assert (result.end, talk.turns) == (GoalEnd.REACHED, [])


async def test_caller_on_the_phone_is_told_that_a_push_will_follow() -> None:
    held = the_facts({}, employee_number=detail("E10001", "heard"), channel="phone")
    talk = Talk("yes", call="CALL-PUSH")

    await talk.get(Slot.EMPLOYEE_ID, held)

    assert talk.said == [
        "I will send a push to the device registered to employee number E10001. Is that right?"
    ]


async def test_yes_that_says_the_number_again_is_a_yes() -> None:
    heard = the_facts({"ticket_ref": detail("IT-1001", "heard")})

    result = await Talk("yes one zero zero one").get(Slot.TICKET_REF, heard)

    assert result.end is GoalEnd.REACHED


async def test_yes_in_words_nobody_listed_confirms_a_detail_when_given_twice() -> None:
    result = await Talk("bang on", "bang on").get(Slot.RESOURCE, HEARD_LARCH)

    assert (result.end, result.facts.needs[0].resource.status) == (
        GoalEnd.REACHED,
        DetailStatus.CONFIRMED,
    )


async def test_yes_in_words_nobody_listed_is_not_enough_given_once() -> None:
    """One remark that no rule can read may be anything. So a yes or a no is asked for."""
    result = await Talk("bang on").get(Slot.RESOURCE, HEARD_LARCH, tries=1)

    assert (result.end, result.facts.needs[0].resource.status) == (
        GoalEnd.GAVE_UP,
        DetailStatus.HEARD,
    )


@pytest.mark.parametrize(
    "part", ["it is juniper", "the harbor place", "plane", "staff", "plain", "junipers", "towers"]
)
async def test_part_of_another_name_is_not_an_unlisted_yes(part: str) -> None:
    """The caller may be correcting us, and only half of the name was heard, or misheard."""
    talk = Talk("bang on", part, "yes")

    await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert len(talk.turns) == 3


@pytest.mark.parametrize(
    ("slot", "heard", "other"),
    [
        (Slot.PRINCIPAL, {"principal": "E10002"}, "cleo"),  # another person
        (Slot.ACCESS_LEVEL, {"access_level": "read-only"}, "contributing"),  # another level
    ],
)
async def test_word_of_another_person_or_level_is_not_an_unlisted_yes(
    slot: Slot, heard: dict[str, object], other: str
) -> None:
    held = the_facts({name: detail(value, "heard") for name, value in heard.items()})
    talk = Talk("bang on", other, "yes")

    await talk.get(slot, held)

    assert len(talk.turns) == 3


async def test_unlisted_yes_said_over_the_second_read_back_is_asked_again() -> None:
    """The caller had not heard the question to its end."""
    talk = Talk("bang on", speech("bang on", barge_in=True), "yes")

    await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert len(talk.turns) == 3


@pytest.mark.parametrize("wait", ["one moment", "slow down", "louder please"])
async def test_request_to_wait_said_twice_does_not_confirm_the_employee_number(wait: str) -> None:
    """No push may follow a number the caller has not agreed to."""
    heard = the_facts({}, employee_number=detail("E10001", "heard"), channel="phone")

    result = await Talk(wait, wait, call="CALL-PUSH").get(Slot.EMPLOYEE_ID, heard, tries=2)

    assert (result.end, result.facts.employee_number.status) == (
        GoalEnd.GAVE_UP,
        DetailStatus.HEARD,
    )


async def test_unlisted_yes_to_an_employee_number_has_to_be_given_twice() -> None:
    """A push goes to that person's phone, and it cannot be taken back."""
    heard = the_facts({}, employee_number=detail("E10001", "heard"), channel="phone")
    talk = Talk("bang on", "bang on", call="CALL-PUSH")

    result = await talk.get(Slot.EMPLOYEE_ID, heard)

    assert (result.end, len(talk.turns)) == (GoalEnd.REACHED, 2)
