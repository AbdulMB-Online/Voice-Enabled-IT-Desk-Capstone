"""Putting details into a call's facts without losing what the caller agreed to (VOI-13)."""

from datetime import datetime

import pytest

from deskagent.contracts import CallFacts, CallId, Channel, Detail, Location, RedactedText, Slot
from deskagent.contracts.enums import DetailStatus
from deskagent.domain.conversation.filling import add_need, keeps_another, put, revised

EMPTY = CallFacts(
    call_id=CallId("CALL-1"),
    revision=1,
    channel=Channel.PHONE,
    started_at=datetime(2026, 11, 9, 9, 0),
)
ONE_NEED = add_need(EMPTY, RedactedText("i need access"))


def with_resource(status: DetailStatus) -> CallFacts:
    need = ONE_NEED.needs[0].model_copy(
        update={"resource": Detail(value="RES-1", status=status, turn=1)}
    )
    return ONE_NEED.model_copy(update={"needs": (need,)})


def test_add_need_each_need_gets_the_next_number() -> None:
    facts = add_need(ONE_NEED, RedactedText("and an update"))

    assert [(need.number, need.statement) for need in facts.needs] == [
        (1, "i need access"),
        (2, "and an update"),
    ]


def test_put_detail_of_a_need_is_recorded_as_heard() -> None:
    facts = put(ONE_NEED, Slot.RESOURCE, "RES-1", turn=2, need_number=1)

    assert facts.needs[0].resource == Detail(value="RES-1", status=DetailStatus.HEARD, turn=2)


def test_put_detail_of_one_need_leaves_the_others() -> None:
    two = add_need(ONE_NEED, RedactedText("second"))

    assert put(two, Slot.RESOURCE, "RES-1", turn=2, need_number=2).needs[0] == two.needs[0]


def test_put_employee_number_belongs_to_the_call() -> None:
    facts = put(EMPTY, Slot.EMPLOYEE_ID, "E1", turn=1, need_number=None)

    assert facts.employee_number == Detail(value="E1", status=DetailStatus.HEARD, turn=1)


def test_put_location_belongs_to_the_call() -> None:
    place = Location.model_validate({"site_id": "SITE-1", "building_id": "BLD-1"})

    facts = put(EMPTY, Slot.LOCATION, place, turn=1, need_number=None)

    assert facts.location == Detail(value=place, status=DetailStatus.HEARD, turn=1)


def test_put_heard_detail_is_replaced_by_newer_speech() -> None:
    facts = put(with_resource(DetailStatus.HEARD), Slot.RESOURCE, "RES-2", turn=3, need_number=1)

    assert facts.needs[0].resource == Detail(value="RES-2", status=DetailStatus.HEARD, turn=3)


@pytest.mark.parametrize("status", [DetailStatus.CONFIRMED, DetailStatus.KEYED])
def test_put_agreed_or_keyed_detail_is_never_replaced_by_speech(status: DetailStatus) -> None:
    before = with_resource(status)

    assert put(before, Slot.RESOURCE, "RES-2", turn=3, need_number=1) == before


def test_put_same_value_again_changes_nothing() -> None:
    before = with_resource(DetailStatus.HEARD)

    assert put(before, Slot.RESOURCE, "RES-1", turn=3, need_number=1) == before


def test_put_unknown_need_is_an_error() -> None:
    with pytest.raises(LookupError):
        put(ONE_NEED, Slot.RESOURCE, "RES-1", turn=2, need_number=7)


def test_revised_changed_facts_go_up_by_one() -> None:
    assert revised(EMPTY, ONE_NEED).revision == 2


def test_revised_unchanged_facts_keep_their_revision() -> None:
    assert revised(EMPTY, EMPTY).revision == 1


@pytest.mark.parametrize(
    ("status", "value", "kept"),
    [
        (DetailStatus.CONFIRMED, "RES-2", True),
        (DetailStatus.KEYED, "RES-2", True),
        (DetailStatus.CONFIRMED, "RES-1", False),
        (DetailStatus.HEARD, "RES-2", False),
    ],
)
def test_keeps_another_only_an_agreed_different_value_stands_in_the_way(
    status: DetailStatus, value: str, kept: bool
) -> None:
    assert keeps_another(with_resource(status), Slot.RESOURCE, value, need_number=1) is kept


def test_keeps_another_the_site_of_an_agreed_building_agrees_with_it() -> None:
    building = Location.model_validate({"site_id": "SITE-1", "building_id": "BLD-1"})
    facts = put(
        with_resource(DetailStatus.HEARD), Slot.LOCATION, building, turn=1, need_number=None
    )
    assert facts.location is not None
    agreed = facts.location.model_copy(update={"status": DetailStatus.CONFIRMED})
    facts = facts.model_copy(update={"location": agreed})

    site = Location.model_validate({"site_id": "SITE-1"})

    assert not keeps_another(facts, Slot.LOCATION, site, need_number=None)


SITE = Location.model_validate({"site_id": "SITE-1"})
BUILDING = Location.model_validate({"site_id": "SITE-1", "building_id": "BLD-1"})


def located(place: Location, status: DetailStatus) -> CallFacts:
    facts = put(ONE_NEED, Slot.LOCATION, place, turn=1, need_number=None)
    assert facts.location is not None
    return facts.model_copy(
        update={"location": facts.location.model_copy(update={"status": status})}
    )


@pytest.mark.parametrize(
    ("known", "status", "said"),
    [
        (SITE, DetailStatus.CONFIRMED, BUILDING),
        (SITE, DetailStatus.HEARD, BUILDING),
        (BUILDING, DetailStatus.HEARD, SITE),
        (BUILDING, DetailStatus.CONFIRMED, SITE),
    ],
)
def test_put_building_and_its_site_are_kept_together(
    known: Location, status: DetailStatus, said: Location
) -> None:
    facts = put(located(known, status), Slot.LOCATION, said, turn=2, need_number=None)

    assert facts.location is not None and facts.location.value == BUILDING


def test_keeps_another_building_in_the_agreed_site_agrees_with_it() -> None:
    facts = located(SITE, DetailStatus.CONFIRMED)

    assert not keeps_another(facts, Slot.LOCATION, BUILDING, need_number=None)


def test_put_building_added_to_an_agreed_site_is_only_heard() -> None:
    facts = put(
        located(SITE, DetailStatus.CONFIRMED), Slot.LOCATION, BUILDING, turn=2, need_number=None
    )

    assert facts.location is not None and facts.location.status is DetailStatus.HEARD
