import pytest
from support.call_agents import detail, the_facts

from deskagent.contracts import CorrectionStep, ReadBackStep, Slot, StepKind
from deskagent.domain.call.changes import detail_steps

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
