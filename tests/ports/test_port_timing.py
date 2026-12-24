import pytest
from support.timing import ManualTimer, ScriptedChance

from deskagent.adapters.clock import SystemChance, SystemTimer
from deskagent.ports import Chance, Timer

TIMERS = [ManualTimer, SystemTimer]
CHANCES = [ScriptedChance, SystemChance]


@pytest.mark.parametrize("make", TIMERS)
async def test_timer_has_moved_on_by_the_time_a_wait_ends(make: type[Timer]) -> None:
    timer = make()
    before = timer.elapsed()

    await timer.sleep(0.01)

    assert timer.elapsed() - before >= 0.01


@pytest.mark.parametrize("make", TIMERS)
def test_timer_never_goes_backwards(make: type[Timer]) -> None:
    timer = make()

    assert timer.elapsed() <= timer.elapsed()


@pytest.mark.parametrize("make", CHANCES)
def test_chance_stays_within_the_range_it_was_given(make: type[Chance]) -> None:
    assert 2.0 <= make().between(2.0, 3.0) <= 3.0


@pytest.mark.parametrize("make", CHANCES)
def test_chance_gives_the_only_value_of_an_empty_range(make: type[Chance]) -> None:
    assert make().between(0.0, 0.0) == 0.0


def test_scripted_chance_gives_each_share_in_turn_and_repeats_the_last() -> None:
    chance = ScriptedChance(0.0, 0.5)

    assert [chance.between(0.0, 4.0) for _ in range(3)] == [0.0, 2.0, 2.0]


async def test_manual_timer_records_each_wait() -> None:
    timer = ManualTimer()
    await timer.sleep(0.25)
    await timer.sleep(2)

    assert timer.waits == [0.25, 2]
