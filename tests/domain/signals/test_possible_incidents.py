"""Which incident signals look like one fault (VOI-25)."""

from datetime import datetime, timedelta

import pytest

from deskagent.contracts import CallId, IncidentSignal, PossibleIncident, SignalledCall
from deskagent.domain.signals.possible import possible_incidents

START = datetime(2026, 9, 3, 9, 0)
WINDOW = timedelta(hours=4)


def signal(call_id: str, hours: float = 0, reference: str | None = None) -> IncidentSignal:
    return IncidentSignal.model_validate(
        {
            "call_id": call_id,
            "started_at": START + timedelta(hours=hours),
            "service_id": "SVC-1",
            "site_id": "SITE-1",
            "symptom_code": "save_failure",
            "affected_count": 1,
            "reference": reference,
        }
    )


def grouped(*signals: IncidentSignal, minimum: int = 2) -> list[list[str]]:
    found = possible_incidents(signals, WINDOW, minimum)
    return [[call.call_id for call in group.calls] for group in found]


def test_possible_incidents_two_calls_close_together_are_suggested() -> None:
    assert possible_incidents((signal("CALL-1"), signal("CALL-2", 1)), WINDOW, 2) == (
        PossibleIncident(
            service_id="SVC-1",
            site_id="SITE-1",
            symptom_code="save_failure",
            calls=(
                SignalledCall(call_id=CallId("CALL-1"), started_at=START, affected_count=1),
                SignalledCall(
                    call_id=CallId("CALL-2"),
                    started_at=START + timedelta(hours=1),
                    affected_count=1,
                ),
            ),
        ),
    )


@pytest.mark.parametrize(
    ("signals", "expected"),
    [
        ((), []),
        ((signal("CALL-1"),), []),
        ((signal("CALL-1"), signal("CALL-2", 4)), [["CALL-1", "CALL-2"]]),
        ((signal("CALL-1"), signal("CALL-2", 4.1)), []),
        ((signal("CALL-2", 1), signal("CALL-1")), [["CALL-1", "CALL-2"]]),
        (
            (signal("CALL-1"), signal("CALL-2", 3), signal("CALL-3", 6)),
            [["CALL-1", "CALL-2", "CALL-3"]],
        ),
        (
            (signal("A", 0), signal("B", 1), signal("C", 9), signal("D", 10)),
            [["A", "B"], ["C", "D"]],
        ),
    ],
    ids=["none", "one", "at the window", "past it", "out of order", "chain", "two groups"],
)
def test_possible_incidents_groups_calls_within_the_window(
    signals: tuple[IncidentSignal, ...], expected: list[list[str]]
) -> None:
    assert grouped(*signals) == expected


def test_possible_incidents_fewer_calls_than_the_minimum_are_left_out() -> None:
    assert grouped(signal("CALL-1"), signal("CALL-2"), minimum=3) == []


@pytest.mark.parametrize(
    ("references", "suggested"),
    [
        (("INC-1", "INC-1"), False),
        (("INC-1", "INC-2"), True),
        (("INC-1", None), True),
        ((None, None), True),
    ],
    ids=["all linked to one", "separate incidents", "a mix", "no incident"],
)
def test_possible_incidents_leaves_out_only_calls_all_linked_to_one_incident(
    references: tuple[str | None, str | None], suggested: bool
) -> None:
    first, second = references

    found = grouped(signal("CALL-1", reference=first), signal("CALL-2", reference=second))

    assert bool(found) is suggested
