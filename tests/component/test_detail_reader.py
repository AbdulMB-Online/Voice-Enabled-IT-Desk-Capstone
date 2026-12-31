"""One detail, read from what the caller said about it (VOI-13)."""

from typing import Any

import pytest
from support.conversation import CONTEXT, WORLD, heard, reader

from deskagent.adapters.fake import FakeDesk, FakeWorld, fake_ports
from deskagent.agents.conversation_config import load_settings
from deskagent.agents.detail_reader import DetailReader
from deskagent.agents.name_finder import NameFinder
from deskagent.contracts import (
    Employee,
    EmployeeNumber,
    Location,
    RequestContext,
    ResourceId,
    Slot,
)
from deskagent.contracts.enums import AccessLevel, BlockReason
from deskagent.ports import Blocked

HERE = Location.model_validate({"site_id": "SITE-1", "building_id": "BLD-1"})
THIS_SITE = Location.model_validate({"site_id": "SITE-1"})


@pytest.mark.parametrize(
    ("slot", "text", "values"),
    [
        (Slot.RESOURCE, "its lark spare glen", {Slot.RESOURCE: "RES-1"}),
        (Slot.SERVICE, "staff male", {Slot.SERVICE: "SVC-2"}),
        (
            Slot.SERVICE,
            "the larkspur glen workspace",
            {Slot.SERVICE: "SVC-1", Slot.RESOURCE: "RES-1"},
        ),
        (Slot.LOCATION, "im at potter house", {Slot.LOCATION: HERE}),
        (Slot.LOCATION, "potter house in silverdale", {Slot.LOCATION: HERE}),
        (Slot.LOCATION, "somewhere in silverdale", {Slot.LOCATION: THIS_SITE}),
        (Slot.LOCATION, "not corrievale im at potter house", {Slot.LOCATION: HERE}),
        (
            Slot.LOCATION,
            "im normally at corrievale but today im in potter house",
            {Slot.LOCATION: HERE},
        ),
        (Slot.LOCATION, "im usually at corrievale today im in potter house", {Slot.LOCATION: HERE}),
        (
            Slot.LOCATION,
            "im in potter house today normally im at corrievale",
            {Slot.LOCATION: HERE},
        ),
        (Slot.LOCATION, "im in potter house and corrievale is down", {Slot.LOCATION: HERE}),
        (Slot.LOCATION, "mail is down at corrievale and im in potter house", {Slot.LOCATION: HERE}),
        (Slot.LOCATION, "i moved from corrievale to potter house", {Slot.LOCATION: HERE}),
        (Slot.LOCATION, "im based at corrievale but im in potter house", {Slot.LOCATION: HERE}),
        (Slot.EMPLOYEE_ID, "e one double zero zero one", {Slot.EMPLOYEE_ID: "E10001"}),
        (Slot.PRINCIPAL, "its for lila calloway", {Slot.PRINCIPAL: "E10001"}),
        (Slot.PRINCIPAL, "one zero zero zero two", {Slot.PRINCIPAL: "E10002"}),
        (Slot.TICKET_REF, "it four nine six three", {Slot.TICKET_REF: "IT-4963"}),
        (Slot.SCOPE, "me and two others", {Slot.SCOPE: 3}),
        (Slot.DEADLINE, "by three pm", {Slot.DEADLINE: "15:00"}),
        (Slot.ACCESS_LEVEL, "red only", {Slot.ACCESS_LEVEL: AccessLevel.READ_ONLY}),
        (Slot.WORKED_BEFORE, "no its new to me", {Slot.WORKED_BEFORE: False}),
        (Slot.SYMPTOM, "it will not open", {Slot.SYMPTOM: "it will not open"}),
        (Slot.SYMPTOM, "like i said it freezes", {Slot.SYMPTOM: "like i said it freezes"}),
        (Slot.SYMPTOM, "not sure but it freezes", {Slot.SYMPTOM: "not sure but it freezes"}),
        (Slot.PRINCIPAL, "its not mine its for sam osei", {Slot.PRINCIPAL: "E10002"}),
        (Slot.DEADLINE, "no rush but by three pm", {Slot.DEADLINE: "15:00"}),
        (
            Slot.TICKET_REF,
            "i dont have it on me oh wait its four nine six three",
            {Slot.TICKET_REF: "IT-4963"},
        ),
        (Slot.WORKED_BEFORE, "it worked yesterday", {Slot.WORKED_BEFORE: True}),
        (Slot.SYMPTOM, "no access", {Slot.SYMPTOM: "no access"}),
        (Slot.RESOURCE, "not larkspur glen juniper lane", {Slot.RESOURCE: "RES-2"}),
        (Slot.RESOURCE, "juniper lane not larkspur glen", {Slot.RESOURCE: "RES-2"}),
        (Slot.RESOURCE, "no its not its larkspur glen", {Slot.RESOURCE: "RES-1"}),
        (Slot.TICKET_REF, "its not its four four seven one", {Slot.TICKET_REF: "IT-4471"}),
        (Slot.RESOURCE, "i dont have larkspur glen", {Slot.RESOURCE: "RES-1"}),
        (Slot.RESOURCE, "im not in the larkspur glen workspace", {Slot.RESOURCE: "RES-1"}),
        (Slot.TICKET_REF, "2310 2310", {Slot.TICKET_REF: "IT-2310"}),
        (Slot.TICKET_REF, "that one 2310", {Slot.TICKET_REF: "IT-2310"}),
        (Slot.TICKET_REF, "2310 one more time", {Slot.TICKET_REF: "IT-2310"}),
        (Slot.TICKET_REF, "oh four four seven one", {Slot.TICKET_REF: "IT-4471"}),
        (
            Slot.TICKET_REF,
            "not one two three four its four four seven one",
            {Slot.TICKET_REF: "IT-4471"},
        ),
    ],
)
async def test_detail_reader_clear_answer_is_read(
    slot: Slot, text: str, values: dict[Slot, object]
) -> None:
    reading = await reader().read(CONTEXT, slot, (heard(text),))

    assert reading is not None and dict(reading.values) == values


@pytest.mark.parametrize(
    ("slot", "text"),
    [
        (Slot.DEADLINE, "theres no rush"),
        (Slot.PRINCIPAL, "its my own"),
        (Slot.PRINCIPAL, "just me"),
        (Slot.TICKET_REF, "no"),
        (Slot.TICKET_REF, "there isnt one"),
        (Slot.TICKET_REF, "i cant find it"),
        (Slot.TICKET_REF, "i never got a number"),
        (Slot.TICKET_REF, "i dont have it on me sorry"),
        (Slot.TICKET_REF, "no ticket number"),
        (Slot.DEADLINE, "no"),
        (Slot.PRINCIPAL, "its for me not for sam osei"),
        (Slot.TICKET_REF, "i dont have the number"),
        (Slot.SYMPTOM, "like i said"),
    ],
)
async def test_detail_reader_answer_with_nothing_to_record_is_still_an_answer(
    slot: Slot, text: str
) -> None:
    reading = await reader().read(CONTEXT, slot, (heard(text),))

    assert reading is not None and reading.values == ()


@pytest.mark.parametrize(
    ("slot", "text"),
    [
        (Slot.RESOURCE, "the printer is broken"),
        (Slot.RESOURCE, "twin peak"),  # two workspaces share the name, so neither is picked
        (Slot.SERVICE, "nothing like that"),
        (Slot.LOCATION, "at home"),
        (Slot.EMPLOYEE_ID, "nine nine nine nine nine"),  # nobody has this number
        (Slot.EMPLOYEE_ID, "i do not know"),
        (Slot.PRINCIPAL, "its for zebedee quux"),
        (Slot.TICKET_REF, "four nine or five nine"),
        (Slot.SCOPE, "a few of us"),
        (Slot.DEADLINE, "by three"),
        (Slot.DEADLINE, "no rush but by three"),
        (Slot.PRINCIPAL, "its not mine"),
        (Slot.RESOURCE, "not larkspur glen"),
        (Slot.RESOURCE, "the juniper one"),
        (Slot.TICKET_REF, "i opened it in 2025"),
        (Slot.TICKET_REF, "i never got a reply about it"),
        (Slot.TICKET_REF, "i didnt get an email back"),
        (Slot.TICKET_REF, "i dont have access yet"),
        (Slot.TICKET_REF, "whenever you can"),
        (Slot.TICKET_REF, "one two three four five six seven"),
        (Slot.PRINCIPAL, "its for priya can you do that for me"),
        (Slot.RESOURCE, "larkspur glen or juniper lane"),
        (Slot.RESOURCE, "larkspur glen and juniper lane"),
        (Slot.LOCATION, "im not at potter house"),
        (Slot.LOCATION, "im at corrievale in potter house"),
        (Slot.LOCATION, "potter house corrievale"),
        (Slot.LOCATION, "im usually at silverdale but today im at corrievale in potter house"),
        (Slot.LOCATION, "potter house at the corrievale site"),
        (Slot.LOCATION, "my site is corrievale and the building is potter house"),
        (Slot.LOCATION, "im at corrievale and im in potter house"),
        (Slot.LOCATION, "corrievale is down im at corrievale in potter house"),
        (Slot.LOCATION, "im in potter house but im at corrievale"),
        (Slot.TICKET_REF, "its not four nine six three"),
        (Slot.ACCESS_LEVEL, "i dont need read only"),
        (Slot.PRINCIPAL, "its not for me"),
        (Slot.TICKET_REF, "i raised it three days ago"),
        (Slot.SYMPTOM, "i dont know sorry"),
        (Slot.SYMPTOM, "im not sure"),
        (Slot.SYMPTOM, "[withheld]"),
        (Slot.WORKED_BEFORE, "hard to say"),
        (Slot.DEVICE, "its the northbay fifteen"),  # Conversation may not read devices
    ],
)
async def test_detail_reader_unclear_answer_is_not_guessed(slot: Slot, text: str) -> None:
    assert await reader().read(CONTEXT, slot, (heard(text),)) is None


async def test_detail_reader_unreadable_first_guess_falls_to_the_next() -> None:
    guesses = (heard("by free pea em", 0.8), heard("by three pm", 0.5))

    reading = await reader().read(CONTEXT, Slot.DEADLINE, guesses)

    assert reading is not None and dict(reading.values) == {Slot.DEADLINE: "15:00"}


async def test_detail_reader_other_close_names_are_kept_as_runners_up() -> None:
    reading = await reader().read(CONTEXT, Slot.RESOURCE, (heard("juniper plane"),))

    assert reading is not None and [match.key for match in reading.runners_up] == ["RES-2"]


async def test_detail_reader_words_of_the_name_are_marked_as_used() -> None:
    reading = await reader().read(CONTEXT, Slot.RESOURCE, (heard("its lark spare glen thanks"),))

    assert reading is not None and {"lark", "spare", "glen"} <= reading.used


@pytest.mark.parametrize(
    ("slot", "likely", "unlikely"),
    [
        (Slot.SCOPE, "its not just me", "its just me"),
        (Slot.ACCESS_LEVEL, "not read only", "read only"),
        (Slot.DEADLINE, "two or three pm", "three pm"),
        (Slot.WORKED_BEFORE, "yes well no", "yes"),
        (Slot.WORKED_BEFORE, "no idea", "yes"),
        (Slot.DEADLINE, "noon tomorrow", "noon"),
    ],
)
async def test_detail_reader_likelier_guess_that_rules_it_out_is_not_overridden(
    slot: Slot, likely: str, unlikely: str
) -> None:
    guesses = (heard(likely, 0.8), heard(unlikely, 0.5))

    assert await reader().read(CONTEXT, slot, guesses) is None


async def test_detail_reader_site_and_building_disagree_in_one_guess_is_unclear() -> None:
    guesses = (heard("im at corrievale in potter house", 0.9), heard("im at corrievale", 0.3))

    assert await reader().read(CONTEXT, Slot.LOCATION, guesses) is None


@pytest.mark.parametrize("slot", [Slot.EMPLOYEE_ID, Slot.PRINCIPAL])
@pytest.mark.parametrize(
    "likely",
    [
        "its not one zero zero zero one",
        "one zero zero zero one or one zero zero zero two",
        "not one zero zero zero one its one zero zero zero nine",
    ],
)
async def test_detail_reader_number_ruled_out_is_not_taken_from_a_less_likely_guess(
    slot: Slot, likely: str
) -> None:
    guesses = (heard(likely, 0.8), heard("its got one zero zero zero one", 0.5))

    assert await reader().read(CONTEXT, slot, guesses) is None


async def test_detail_reader_misheard_number_is_still_taken_from_the_next_guess() -> None:
    guesses = (heard("one zero something zero one", 0.8), heard("one zero zero zero one", 0.5))

    reading = await reader().read(CONTEXT, Slot.EMPLOYEE_ID, guesses)

    assert reading is not None and dict(reading.values) == {Slot.EMPLOYEE_ID: "E10001"}


async def test_detail_reader_own_request_leaves_the_rest_to_be_read() -> None:
    reading = await reader().read(CONTEXT, Slot.PRINCIPAL, (heard("its my own on larkspur glen"),))

    assert reading is not None and not {"larkspur", "glen"} & reading.used


async def named(said: str, *people: str) -> str | None:
    """The number of the person found among these, who are E1, E2 and so on."""
    employees = [
        {
            "employee_id": f"EMP-{place}",
            "employee_number": f"E{place}",
            "name": name,
            "site_id": "SITE-1",
            "building_id": "BLD-1",
            "department": "d",
            "title": "t",
        }
        for place, name in enumerate(people, start=1)
    ]
    ports = fake_ports(FakeDesk(FakeWorld.model_validate({"employees": employees})))
    settings = load_settings()
    finder = NameFinder(ports.catalog, ports.directory, settings.names)
    reading = await DetailReader(finder, ports.directory, settings).person_named(CONTEXT, said)
    return str(dict(reading.values)[Slot.PRINCIPAL]) if reading else None


@pytest.mark.parametrize(
    ("said", "number"),
    [
        ("priya nair", "E1"),
        ("priya nairs", "E1"),
        ("pria nair", "E1"),  # misheard, but a whole name
        ("shah", "E2"),
        ("cleos", "E3"),
        ("e three", "E3"),
    ],
)
async def test_detail_reader_person_named_whole_or_by_a_part_only_they_have_is_found(
    said: str, number: str
) -> None:
    assert await named(said, "Priya Nair", "Priya Shah", "Cleo Marsh") == number


@pytest.mark.parametrize("said", ["priya", "priyas", "pria", "priyas name", "cleo and priyas"])
async def test_detail_reader_person_named_by_a_part_that_several_have_is_nobody(said: str) -> None:
    assert await named(said, "Priya Nair", "Priya Shah", "Cleo Marsh") is None


async def test_detail_reader_person_named_as_two_people_are_is_nobody() -> None:
    assert await named("priya nair", "Priya Nair", "Priya Nair") is None


class RefusingDirectory:
    """A guard that lets no number be looked up."""

    def __init__(self, reason: BlockReason) -> None:
        self._reason = reason
        self._directory = fake_ports(FakeDesk(WORLD)).directory
        self.search_by_name = self._directory.search_by_name

    async def find_by_number(
        self, context: RequestContext, number: EmployeeNumber
    ) -> Employee | None:
        raise Blocked(self._reason)


def refusing_reader(reason: BlockReason) -> DetailReader:
    directory, settings = RefusingDirectory(reason), load_settings()
    catalog = fake_ports(FakeDesk(WORLD)).catalog
    finder = NameFinder(catalog, directory, settings.names)
    return DetailReader(finder, directory, settings)


async def test_detail_reader_number_that_may_be_a_secret_is_nobodys_number() -> None:
    refused = refusing_reader(BlockReason.SUSPECTED_SECRET)

    assert await refused.read(CONTEXT, Slot.EMPLOYEE_ID, (heard("one zero zero zero one"),)) is None


async def test_detail_reader_any_other_refusal_reaches_the_caller() -> None:
    refused = refusing_reader(BlockReason.WRONG_CALL)

    with pytest.raises(Blocked):
        await refused.read(CONTEXT, Slot.EMPLOYEE_ID, (heard("one zero zero zero one"),))


async def test_detail_reader_name_ruled_out_is_not_taken_from_a_less_likely_guess() -> None:
    guesses = (heard("not larkspur glen", 0.8), heard("got larkspur glen", 0.5))

    assert await reader().read(CONTEXT, Slot.RESOURCE, guesses) is None


class RefusingRecords:
    """A guard that takes every record ID for a secret, though names may be searched."""

    def __init__(self) -> None:
        self._catalog = fake_ports(FakeDesk(WORLD)).catalog

    def __getattr__(self, name: str) -> object:
        if name in {"resource", "building"}:
            return self._refuse
        return getattr(self._catalog, name)

    async def _refuse(self, context: RequestContext, key: str) -> None:
        raise Blocked(BlockReason.SUSPECTED_SECRET)


def reader_without_records() -> DetailReader:
    ports, settings = fake_ports(FakeDesk(WORLD)), load_settings()
    catalog: Any = RefusingRecords()
    finder = NameFinder(catalog, ports.directory, settings.names)
    return DetailReader(finder, ports.directory, settings)


@pytest.mark.parametrize(
    ("slot", "text", "values"),
    [
        (Slot.LOCATION, "potter house", {Slot.LOCATION: HERE}),
        (Slot.SERVICE, "larkspur glen", {Slot.SERVICE: "SVC-1", Slot.RESOURCE: "RES-1"}),
    ],
)
async def test_detail_reader_record_id_that_looks_like_a_secret_does_not_fail_the_reply(
    slot: Slot, text: str, values: dict[Slot, object]
) -> None:
    reading = await reader_without_records().read(CONTEXT, slot, (heard(text),))

    assert reading is not None and dict(reading.values) == values


async def test_detail_reader_service_of_a_record_it_may_not_look_up_is_unknown() -> None:
    assert await reader_without_records().service_of(CONTEXT, ResourceId("RES-1")) is None


@pytest.mark.parametrize("text", ["contributing", "read"])
async def test_detail_reader_word_of_an_access_level_names_something(text: str) -> None:
    assert await reader().names_something(CONTEXT, (heard(text),))


async def test_detail_reader_words_of_no_name_or_level_name_nothing() -> None:
    assert not await reader().names_something(CONTEXT, (heard("bang on"),))


@pytest.mark.parametrize(
    "text",
    [
        "corrievale third floor potter house",
        "corrievale on floor three of potter house",
        "potter house third floor corrievale",
        "corrievale room twelve in potter house",
    ],
)
async def test_reader_building_in_another_site_beside_a_floor_is_unclear(text: str) -> None:
    assert await reader().read(CONTEXT, Slot.LOCATION, [heard(text)]) is None


# "Staff Mail" is the only service with "mail" in its name.


async def test_detail_reader_answer_naming_a_service_by_one_word_is_that_service() -> None:
    """A caller says "the mail", not the whole name. It is read back in full before use."""
    reading = await reader().read(CONTEXT, Slot.SERVICE, [heard("its the mail")], answering=True)

    assert reading is not None and reading.values == ((Slot.SERVICE, "SVC-2"),)


@pytest.mark.parametrize("said", ["its not the mail", "the mail or printing"])
async def test_detail_reader_answer_ruling_a_one_word_name_out_is_not_read(said: str) -> None:
    assert await reader().read(CONTEXT, Slot.SERVICE, [heard(said)], answering=True) is None


async def test_detail_reader_one_word_of_a_service_outside_an_answer_is_not_read() -> None:
    assert await reader().read(CONTEXT, Slot.SERVICE, [heard("its the mail")]) is None


async def test_detail_reader_workspace_with_a_word_of_a_service_in_its_name_is_the_workspace() -> (
    None
):
    """ "Twin Peak Mail" would name the workspace, not Staff Mail. Here: a workspace named in
    full wins over a service that shares one word with what was said."""
    reading = await reader().read(
        CONTEXT, Slot.SERVICE, [heard("the larkspur glen workspace for mail")], answering=True
    )

    assert reading is not None and reading.values[0] == (Slot.RESOURCE, "RES-1")


NOTHING = frozenset({"uh", "hi", "the"})


async def test_detail_reader_service_named_alone_is_the_one_with_that_word_in_its_name() -> None:
    reading = await reader().service_named_alone(CONTEXT, [heard("uh hi the mail")], NOTHING)

    assert reading is not None and reading.values == ((Slot.SERVICE, "SVC-2"),)


@pytest.mark.parametrize("said", ["uh hi the mail is down", "uh hi", "the mail the workspaces"])
async def test_detail_reader_service_named_alone_needs_one_name_and_nothing_else(
    said: str,
) -> None:
    assert await reader().service_named_alone(CONTEXT, [heard(said)], NOTHING) is None


async def test_detail_reader_service_named_alone_gives_way_to_a_workspace_that_fits() -> None:
    nothing = NOTHING | {"larkspur", "glen"}

    reading = await reader().service_named_alone(CONTEXT, [heard("larkspur glen mail")], nothing)

    assert reading is None


async def test_detail_reader_answer_with_an_hour_alone_is_a_time_in_the_working_day() -> None:
    """ "Before three" is 15:00 when it answers our question about a deadline."""
    reading = await reader().read(
        CONTEXT, Slot.DEADLINE, [heard("my meeting is at three so before then")], answering=True
    )

    assert reading is not None and reading.values == ((Slot.DEADLINE, "15:00"),)


async def test_detail_reader_hour_alone_outside_an_answer_is_not_a_deadline() -> None:
    """In an opening "at three" may be about anything."""
    assert await reader().read(CONTEXT, Slot.DEADLINE, [heard("it broke at three")]) is None
