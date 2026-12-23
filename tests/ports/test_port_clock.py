from datetime import datetime

import pytest

from deskagent.adapters.clock import FixedClock, SystemClock
from deskagent.ports import Clock

CALL_START = datetime(2026, 9, 3, 13, 4)


@pytest.mark.parametrize("clock", [FixedClock(CALL_START), SystemClock()], ids=["fixed", "system"])
def test_clock_answers_without_a_time_zone(clock: Clock) -> None:
    assert clock.now().tzinfo is None


def test_fixed_clock_stays_at_the_time_it_was_given() -> None:
    assert FixedClock(CALL_START).now() == CALL_START


def test_fixed_clock_refuses_a_time_with_a_zone() -> None:
    with pytest.raises(ValueError, match="zone"):
        FixedClock(datetime.fromisoformat("2026-09-03T13:04+00:00"))
