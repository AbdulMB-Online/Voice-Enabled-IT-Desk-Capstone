import pytest
from support.call_agents import detail, the_facts

from deskagent.contracts import CorrectionStep, ReadBackStep, Slot, StepKind
from deskagent.domain.call.changes import corrected_needs, detail_steps

READ_BACK = ReadBackStep(kind=StepKind.READ_BACK, slot=Slot.RESOURCE)
CORRECTION = CorrectionStep(kind=StepKind.CORRECTION, slot=Slot.RESOURCE)


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ({}, {"resource": detail("RES-1")}, (READ_BACK,)),
        ({"resource": detail("RES-1", "heard")}, {"resource": detail("RES-1")}, (READ_BACK,)),
        (
            {"resource": detail("RES-1")},
            {"resource": detail("RES-2")},
            (CORRECTION, READ_BACK),
        ),
        ({"resource": detail("RES-1")}, {"resource": detail("RES-2", "heard")}, (CORRECTION,)),
        ({"resource": detail("RES-1")}, {"resource": detail("RES-1")}, ()),
        ({}, {"resource": detail("RES-1", "heard")}, ()),
        ({"resource": detail("RES-1")}, {}, ()),
    ],
)
def test_detail_steps_new_facts_log_what_was_agreed_or_corrected(
    before: dict[str, object], after: dict[str, object], expected: object
) -> None:
    assert detail_steps(the_facts(before), the_facts(after, revision=2)) == expected


def test_detail_steps_first_facts_log_a_confirmed_employee_number() -> None:
    facts = the_facts(employee_number=detail("E10001"))

    assert detail_steps(None, facts) == (
        ReadBackStep(kind=StepKind.READ_BACK, slot=Slot.EMPLOYEE_ID),
    )


def test_corrected_needs_names_the_need_with_a_new_detail() -> None:
    after = the_facts({}, {"deadline": detail("15:00")}, revision=2)

    assert corrected_needs(the_facts({}, {}), after) == {2}


def test_corrected_needs_agreeing_to_a_detail_corrects_nothing() -> None:
    heard = the_facts({"deadline": detail("15:00", "heard")})
    agreed = the_facts({"deadline": detail("15:00")}, revision=2)

    assert corrected_needs(heard, agreed) == frozenset()


def test_corrected_needs_a_detail_taken_back_is_a_correction() -> None:
    given = the_facts({"deadline": detail("15:00")})

    assert corrected_needs(given, the_facts(revision=2)) == {1}


@pytest.mark.parametrize("before", [None, detail({"site_id": "SITE-SOUTH"}, "heard")])
def test_corrected_needs_a_location_no_decision_could_use_corrects_nothing(
    before: dict[str, object] | None,
) -> None:
    after = the_facts(revision=2, location=detail({"site_id": "SITE-NORTH"}))

    assert corrected_needs(the_facts(location=before), after) == frozenset()


def test_corrected_needs_an_agreed_location_that_changes_is_a_correction() -> None:
    before = the_facts(location=detail({"site_id": "SITE-SOUTH"}))
    after = the_facts(revision=2, location=detail({"site_id": "SITE-NORTH"}))

    assert corrected_needs(before, after) == {0}
