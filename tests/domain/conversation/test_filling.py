"""Putting details into a call's facts, and replacing one the caller corrects (VOI-13, VOI-14)."""

from datetime import datetime

import pytest

from deskagent.contracts import CallFacts, CallId, Channel, Detail, Location, RedactedText, Slot
from deskagent.contracts.enums import DetailStatus
from deskagent.domain.conversation import filling
from deskagent.domain.conversation.filling import add_need, cleared, put, put_back, revised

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
def test_put_correction_of_an_agreed_or_keyed_detail_is_only_heard(status: DetailStatus) -> None:
    facts = put(with_resource(status), Slot.RESOURCE, "RES-2", turn=3, need_number=1)

    assert facts.needs[0].resource == Detail(value="RES-2", status=DetailStatus.HEARD, turn=3)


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


def test_put_building_added_to_an_agreed_site_is_only_heard() -> None:
    facts = put(
        located(SITE, DetailStatus.CONFIRMED), Slot.LOCATION, BUILDING, turn=2, need_number=None
    )

    assert facts.location is not None and facts.location.status is DetailStatus.HEARD


def with_number(status: DetailStatus) -> CallFacts:
    number = Detail(value="E10001", status=status, turn=1)
    return ONE_NEED.model_copy(update={"employee_number": number})


@pytest.mark.parametrize("status", [DetailStatus.CONFIRMED, DetailStatus.KEYED])
def test_put_agreed_employee_number_is_fixed_for_the_call(status: DetailStatus) -> None:
    """A push may have gone to it, and no other number may be tried after a denial."""
    before = with_number(status)

    assert put(before, Slot.EMPLOYEE_ID, "E10002", turn=3, need_number=None) == before


@pytest.mark.parametrize("status", list(DetailStatus))
def test_cleared_detail_of_a_need_is_gone_even_if_agreed(status: DetailStatus) -> None:
    assert cleared(with_resource(status), Slot.RESOURCE, need_number=1) == ONE_NEED


@pytest.mark.parametrize("status", list(DetailStatus))
def test_put_back_detail_is_as_it_was_before_it_was_cleared(status: DetailStatus) -> None:
    before = with_resource(status)
    without = cleared(before, Slot.RESOURCE, need_number=1)

    assert put_back(without, Slot.RESOURCE, before.needs[0].resource, need_number=1) == before


def test_cleared_heard_employee_number_is_gone() -> None:
    facts = with_number(DetailStatus.HEARD)

    assert cleared(facts, Slot.EMPLOYEE_ID, need_number=None) == ONE_NEED


def test_cleared_agreed_employee_number_stays() -> None:
    facts = with_number(DetailStatus.CONFIRMED)

    assert cleared(facts, Slot.EMPLOYEE_ID, need_number=None) == facts


@pytest.mark.parametrize(
    ("before", "slot", "need_number"),
    [
        (with_resource(DetailStatus.HEARD), Slot.RESOURCE, 1),
        (with_number(DetailStatus.HEARD), Slot.EMPLOYEE_ID, None),
    ],
)
def test_confirmed_only_the_status_of_that_detail_changes(
    before: CallFacts, slot: Slot, need_number: int | None
) -> None:
    after = {Slot.RESOURCE: with_resource, Slot.EMPLOYEE_ID: with_number}[slot]

    assert filling.confirmed(before, slot, need_number=need_number) == after(DetailStatus.CONFIRMED)


@pytest.mark.parametrize("before", [ONE_NEED, with_resource(DetailStatus.HEARD)])
def test_put_keyed_value_is_recorded_as_keyed_even_if_heard_before(before: CallFacts) -> None:
    facts = put(before, Slot.RESOURCE, "RES-1", turn=3, need_number=1, status=DetailStatus.KEYED)

    assert facts.needs[0].resource == Detail(value="RES-1", status=DetailStatus.KEYED, turn=3)


def test_confirmed_detail_that_is_not_there_is_an_error() -> None:
    with pytest.raises(LookupError):
        filling.confirmed(ONE_NEED, Slot.RESOURCE, need_number=1)


@pytest.mark.parametrize("status", [DetailStatus.CONFIRMED, DetailStatus.KEYED])
def test_in_doubt_agreed_number_is_only_heard_again(status: DetailStatus) -> None:
    after = filling.in_doubt(with_number(status), Slot.EMPLOYEE_ID, need_number=None)

    assert after == with_number(DetailStatus.HEARD)


def test_in_doubt_detail_that_is_not_there_is_an_error() -> None:
    with pytest.raises(LookupError):
        filling.in_doubt(ONE_NEED, Slot.RESOURCE, need_number=1)
