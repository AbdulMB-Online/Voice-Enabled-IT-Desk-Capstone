"""Counts, times, access levels and yes or no, from a caller's words (VOI-13)."""

import pytest

from deskagent.contracts import AccessLevel
from deskagent.domain.conversation.details import (
    access_level,
    affected_count,
    clock_time,
    says_no_deadline,
    worked_before,
    yes_or_no,
)


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("just me as far as I know", 1),
        ("me only so far", 1),
        ("nobody else around me has it", 1),
        ("only my laptop everyone else is fine", 1),
        ("I'm the only one", 1),
        ("three of us now", 3),
        ("only three of us", 3),
        ("it's not just me, there are three of us", 3),
        ("eight people here have it and I'm one of them", 8),
        ("me and eight others are all seeing it", 9),
        ("me and two colleagues", 3),
        ("forty including me", 40),
        ("me and three people on my team", 4),
        ("we are seven in total", 7),
        ("just twelve", 12),
        ("oh just me", 1),
        ("three people and me", 4),
        ("two others plus myself", 3),
        ("just me and two others", 3),
        ("hold on, the two people beside me have the same thing", 3),
        ("two others here have lost it too so it's three of us", 3),
    ],
)
def test_affected_count_clear_answer_includes_the_caller(text: str, count: int) -> None:
    assert affected_count(text) == count


@pytest.mark.parametrize(
    "text",
    [
        "",
        "it's not just me",
        "it isn't only me",
        "I'm not the only one",
        "me and a few others",
        "two or three of us",
        "two hundred people",
        "three others have it",
        "zero",
        "since nine it's been just me",
        "only my team",
        "just me and my manager",
        "everyone on floor three",
        "it's been down since nine",
        "building four",
    ],
)
def test_affected_count_unclear_answer_is_not_guessed(text: str) -> None:
    assert affected_count(text) is None


@pytest.mark.parametrize(
    ("text", "time"),
    [
        ("by four thirty pm", "16:30"),
        ("by three pm", "15:00"),
        ("nope eleven am", "11:00"),
        ("by twelve pm", "12:00"),
        ("twelve fifteen am", "00:15"),
        ("4:30pm", "16:30"),
        ("three oh five p.m.", "15:05"),
        ("I am hoping for nine forty five am", "09:45"),
        ("by noon", "12:00"),
        ("oh three pm", "15:00"),
        ("half past three pm", "15:30"),
        ("quarter past nine am", "09:15"),
        ("a quarter to five pm", "16:45"),
        ("quarter to one pm", "12:45"),
        ("twenty five past two pm", "14:25"),
    ],
)
def test_clock_time_time_with_morning_or_afternoon_is_read(text: str, time: str) -> None:
    assert clock_time(text) == time


@pytest.mark.parametrize(
    "text",
    [
        "",
        "by three",
        "I am not sure",
        "thirteen pm",
        "zero pm",
        "four sixty pm",
        "one two pm",
        "three pm or four pm",
        "by midnight",
        "two or three pm",
        "between two and three pm",
        "five to six pm",
        "some time after three pm",
        "not three pm",
        "half past thirteen pm",
        "a hundred people by three pm",
    ],
)
def test_clock_time_unclear_time_is_not_guessed(text: str) -> None:
    assert clock_time(text) is None


@pytest.mark.parametrize("text", ["no deadline", "there's no rush", "it is not urgent"])
def test_says_no_deadline_caller_without_one_is_recognized(text: str) -> None:
    assert says_no_deadline(text)


@pytest.mark.parametrize("text", ["by three pm", "no that is wrong", "", "no rush but by three"])
def test_says_no_deadline_other_answer_is_not(text: str) -> None:
    assert not says_no_deadline(text)


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("read only", AccessLevel.READ_ONLY),
        ("red only", AccessLevel.READ_ONLY),
        ("no I meant contributor", AccessLevel.CONTRIBUTOR),
    ],
)
def test_access_level_named_level_is_read(text: str, level: AccessLevel) -> None:
    assert access_level(text, minimum=0.85) == level


@pytest.mark.parametrize(
    "text",
    [
        "",
        "I need only a day",
        "not read only",
        "I don't need read only",
        "read only or contributor",
        "full access",
    ],
)
def test_access_level_unclear_level_is_not_guessed(text: str) -> None:
    assert access_level(text, minimum=0.85) is None


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("yes it was fine yesterday", True),
        ("Yeah.", True),
        ("no it's new to me", False),
        ("nope", False),
    ],
)
def test_yes_or_no_clear_answer_is_read(text: str, answer: bool) -> None:
    assert yes_or_no(text) is answer


@pytest.mark.parametrize("text", ["", "I had it before", "yes well no"])
def test_yes_or_no_unclear_answer_is_not_guessed(text: str) -> None:
    assert yes_or_no(text) is None


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("yes", True),
        ("it worked yesterday", True),
        ("I had it before", True),
        ("it's not working now but it was fine before", True),
        ("it was working this morning", True),
        ("no it's new to me", False),
        ("I have never had it", False),
        ("I haven't had it before", False),
        ("nope", False),
    ],
)
def test_worked_before_clear_answer_is_read(text: str, answer: bool) -> None:
    assert worked_before(text) is answer


@pytest.mark.parametrize(
    "text",
    [
        "",
        "hard to say",
        "no it was working fine yesterday",
        "yes it has never worked",
        "it hasn't worked since yesterday",
        "this is the first time it's happened",
        "I've never had a problem before",
        "never worked at home but it worked in the office",
    ],
)
def test_worked_before_unclear_answer_is_not_guessed(text: str) -> None:
    assert worked_before(text) is None
