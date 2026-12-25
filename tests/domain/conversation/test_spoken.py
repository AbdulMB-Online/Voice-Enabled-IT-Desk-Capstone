"""Values as they are spoken (VOI-14)."""

import pytest

from deskagent.domain.conversation.spoken import people, twelve_hour


@pytest.mark.parametrize(
    ("time", "said"),
    [("16:30", "4:30 pm"), ("09:05", "9:05 am"), ("12:00", "12:00 pm"), ("00:15", "12:15 am")],
)
def test_twelve_hour_time_is_said_with_its_half_of_the_day(time: str, said: str) -> None:
    assert twelve_hour(time) == said


@pytest.mark.parametrize(("count", "said"), [(1, "only you"), (4, "4 people, including you")])
def test_people_count_includes_the_caller(count: int, said: str) -> None:
    assert people(count) == said
