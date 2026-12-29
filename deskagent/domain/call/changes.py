"""Which details a new set of facts settled or changed, for the step log."""

from collections.abc import Iterator

from deskagent.contracts import (
    CallFacts,
    CorrectionStep,
    Detail,
    DetailStatus,
    Need,
    ReadBackStep,
    Slot,
    StepKind,
)

_FIELDS_OF_THE_CALL = {Slot.EMPLOYEE_ID: "employee_number", Slot.LOCATION: "location"}
_Details = dict[tuple[int, Slot], Detail[object]]


def detail_steps(
    before: CallFacts | None, after: CallFacts
) -> tuple[ReadBackStep | CorrectionStep, ...]:
    held = dict(_details(before)) if before is not None else {}
    return tuple(_steps(held, dict(_details(after))))


def corrected_needs(before: CallFacts, after: CallFacts) -> frozenset[int]:
    """The needs with a detail that is new or different. Need 0 is the call as a whole.

    Saying the same thing again, or agreeing to it, corrects nothing. Nor does a location that
    no earlier decision could have used: one given for the first time, or so far only heard.
    """
    held, now = dict(_details(before)), dict(_details(after))
    used = before.location is not None and before.location.status is not DetailStatus.HEARD
    return frozenset(
        place[0]
        for place in held.keys() | now.keys()
        if _value(held, place) != _value(now, place) and (place[1] is not Slot.LOCATION or used)
    )


def _value(details: _Details, place: tuple[int, Slot]) -> object:
    detail = details.get(place)
    return detail.value if detail is not None else None


def _steps(held: _Details, now: _Details) -> Iterator[ReadBackStep | CorrectionStep]:
    for place, detail in now.items():
        slot, earlier = place[1], held.get(place)
        same = earlier is not None and earlier.value == detail.value
        if earlier is not None and earlier.confirmed and not same:
            yield CorrectionStep(kind=StepKind.CORRECTION, slot=slot)
        if detail.confirmed and not (same and earlier is not None and earlier.confirmed):
            yield ReadBackStep(kind=StepKind.READ_BACK, slot=slot)


def _details(facts: CallFacts) -> Iterator[tuple[tuple[int, Slot], Detail[object]]]:
    """Every detail given so far, by need. Details of the whole call are under need 0."""
    for slot, field in _FIELDS_OF_THE_CALL.items():
        detail = getattr(facts, field)
        if detail is not None:
            yield (0, slot), detail
    for need in facts.needs:
        for name in Need.model_fields:
            detail = getattr(need, name)
            if isinstance(detail, Detail):
                yield (need.number, Slot(name)), detail
