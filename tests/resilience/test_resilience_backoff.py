"""Full jitter: anywhere from no wait to the doubled base, and never over the cap."""

import pytest
from hypothesis import given
from hypothesis import strategies as st
from support.timing import ScriptedChance

from deskagent.resilience.backoff import full_jitter
from deskagent.settings import BackoffSettings

BACKOFF = BackoffSettings(base_seconds=0.1, cap_seconds=1)


@pytest.mark.parametrize(("retry", "longest"), [(0, 0.1), (1, 0.2), (2, 0.4), (3, 0.8)])
def test_full_jitter_doubles_the_longest_wait_with_each_retry(retry: int, longest: float) -> None:
    assert full_jitter(BACKOFF, retry, ScriptedChance(1.0)) == pytest.approx(longest)


@pytest.mark.parametrize("retry", [4, 10, 2000])
def test_full_jitter_never_waits_longer_than_the_cap(retry: int) -> None:
    assert full_jitter(BACKOFF, retry, ScriptedChance(1.0)) == 1


def test_full_jitter_can_be_no_wait_at_all() -> None:
    assert full_jitter(BACKOFF, 3, ScriptedChance(0.0)) == 0


def test_full_jitter_asks_chance_for_the_whole_range_from_nothing() -> None:
    chance = ScriptedChance(0.5)
    full_jitter(BACKOFF, 1, chance)

    assert chance.ranges == [(0.0, pytest.approx(0.2))]


@given(retry=st.integers(min_value=0, max_value=5000), share=st.floats(min_value=0, max_value=1))
def test_full_jitter_is_always_between_nothing_and_the_cap(retry: int, share: float) -> None:
    assert 0 <= full_jitter(BACKOFF, retry, ScriptedChance(share)) <= BACKOFF.cap_seconds
