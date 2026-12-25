"""One model rests after its provider says it was asked too often."""

import pytest
from support.timing import ManualTimer

from deskagent.resilience.cooldown import Cooldown
from deskagent.settings import CooldownSettings

SETTINGS = CooldownSettings(limits_in_a_row=3, rest_seconds=30)


def limited(*retry_after: float | None) -> float:
    cooldown = Cooldown(SETTINGS, ManualTimer())
    for seconds in retry_after:
        cooldown.limited(seconds)
    return cooldown.seconds_left()


@pytest.mark.parametrize(
    ("answers", "left"),
    [
        ((), 0),
        ((None,), 0),
        ((2.0,), 2),
        ((5.0, 1.0), 5),
        ((None, None, None), 30),
        ((None, None, 45.0), 45),
    ],
    ids=["never", "once", "told-how-long", "longest-kept", "repeated", "told-longer"],
)
def test_cooldown_rests_as_long_as_it_should(answers: tuple[float | None, ...], left: int) -> None:
    assert limited(*answers) == left


def test_cooldown_ends_when_its_time_has_passed() -> None:
    timer = ManualTimer()
    cooldown = Cooldown(SETTINGS, timer)
    cooldown.limited(2)
    timer.advance(2)

    assert cooldown.seconds_left() == 0


def test_cooldown_an_answer_starts_the_count_again() -> None:
    cooldown = Cooldown(SETTINGS, ManualTimer())
    cooldown.limited(None)
    cooldown.limited(None)
    cooldown.answered()
    cooldown.limited(None)

    assert cooldown.seconds_left() == 0
