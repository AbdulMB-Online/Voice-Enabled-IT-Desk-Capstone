"""Counts, times, access levels and yes or no, from a caller's words (VOI-13)."""

from datetime import date

import pytest

from deskagent.contracts import AccessLevel
from deskagent.domain.conversation.details import (
    access_level,
    affected_count,
    clock_time,
    own_request,
    says_no_deadline,
    worked_before,
    working_day_time,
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
        ("that one is only me", 1),
        ("this one is just me", 1),
        ("the other one is just my laptop", 1),
        ("the second one is four of us", 4),
        ("that one is only me and one other", 2),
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
        ("three people besides me", 4),
        ("just me and it's urgent", 1),
        ("just me and I'd like it fixed", 1),
        ("just me, no idea what happened", 1),
        ("it's not just me, it's ten people", 10),
        ("three people not including me", 4),
        ("five people excluding me", 6),
        ("two others plus myself", 3),
        ("just me and two others", 3),
        ("hold on, the two people beside me have the same thing", 3),
        ("two others here have lost it too so it's three of us", 3),
        # Others who share the caller's problem are counted with the caller.
        ("two colleagues here see the same thing", 3),
        ("three coworkers have the same problem", 4),
        ("two colleagues get it too", 3),
        ("two others have it as well", 3),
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
        "that one is not only me",
        "me and a few others",
        "two or three of us",
        "two hundred people",
        "three others have it",
        "zero",
        "since nine it's been just me",
        "only my team",
        "I don't think it's just me",
        "not sure if it's just me",
        "it can't be just me",
        "just me or my team",
        "nobody else but Priya",
        "just me and my manager",
        "everyone on floor three",
        "it's been down since nine",
        "building four",
        "just me and Imran",
        "just me and Isaac",
        "only me and Ian",
        "it's not ten people",
        "it's not three of us",
        "not sure about ten people",
        "it isn't about ten people",
        "it's not just three of us",
        "there aren't ten people",
        "I don't think it's ten people",
        "not me and two others",
        "two colleagues",
        "two colleagues are here today",
        "two colleagues do not see the same thing",
        "two colleagues are fine too",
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
        ("I've got until three pm", "15:00"),
        ("oh three pm", "15:00"),
        ("half past three pm", "15:30"),
        ("quarter past nine am", "09:15"),
        ("a quarter to five pm", "16:45"),
        ("quarter to one pm", "12:45"),
        ("twenty five past two pm", "14:25"),
        ("by three pm today", "15:00"),
        ("it broke on friday and i need it by three pm", "15:00"),
        ("three pm on the third floor", "15:00"),
        ("it broke yesterday i need it by three pm", "15:00"),
        ("im away tomorrow so i need it by three pm", "15:00"),
        ("by three pm because im away tomorrow", "15:00"),
        ("it broke two days ago i need it by three pm", "15:00"),
        ("i need the second one by three pm", "15:00"),
        ("it has been down since monday i need it by three pm", "15:00"),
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
        "some time after about three pm",
        "not until three pm",
        "since three pm",
        "a hundred people by three pm",
        "by three pm tomorrow",
        "friday at nine am",
        "tomorrow morning by half past nine am",
        "noon on monday",
        "three pm at the latest on thursday",
        "nine am next week",
        "by three pm on the tenth",
        "november twelve at three pm",
        "the twenty first of november at three pm",
        "by three pm the day after tomorrow",
        "tomorrow sometime around three pm",
        "tomorrow no later than three pm",
        "in two days by three pm",
        "by three pm in a couple of days",
        "on twelve november by three pm",
        "three pm two days from now",
        "on friday i need it by three pm",
        "i need it tomorrow and i want it by three pm",
        "by three pm but i mean tomorrow",
        "three pm until five pm",
        "three pm or later",
    ],
)
def test_clock_time_unclear_time_is_not_guessed(text: str) -> None:
    assert clock_time(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "no deadline",
        "there's no rush",
        "it is not urgent",
        "no",
        "um no not really",
        "none",
        "no there isn't one",
        "whenever",
        "whenever you can",
        "any time you like",
        "there isn't a deadline",
    ],
)
def test_says_no_deadline_caller_without_one_is_recognized(text: str) -> None:
    assert says_no_deadline(text)


@pytest.mark.parametrize(
    "text",
    [
        "by three pm",
        "no that is wrong",
        "",
        "no rush but by three",
        "no tomorrow",
        "yes",
        "no rush but by next week",
        "no rush, before the end of the week",
        "not urgent but soon",
    ],
)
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
        ("no I haven't had access", False),
        ("it never worked", False),
        ("never", False),
        ("it didn't work before", False),
        ("it used to work", True),
        ("it used to", True),
        ("it worked yesterday, no idea what happened", True),
        ("it worked yesterday, nothing has changed", True),
        ("yes, I don't know why it stopped", True),
        ("no idea what happened, it worked yesterday", True),
        ("it worked yesterday, can you check if it's down", True),
        ("no, no idea why", False),
        ("it worked yesterday, I don't know if something changed", True),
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
        "no it hasn't worked since yesterday",
        "yes I haven't had access",
        "it never crashed before",
        "it has never failed before",
        "it has not been broken before",
        "I don't think it worked before",
        "I don't know if it worked before",
        "nothing worked",
        "it hardly ever worked",
        "it used to not work",
        "I used to get errors",
        "this is the first time it's happened",
        "I've never had a problem before",
        "never worked at home but it worked in the office",
        "no idea",
        "no idea I'm afraid",
        "I have no clue sorry",
        "no idea whether it worked before",
        "it worked before not sure",
        "it worked yesterday maybe",
        "yes I think so but I'm not sure",
        "nothing else worked",
        "no idea what worked before",
    ],
)
def test_worked_before_unclear_answer_is_not_guessed(text: str) -> None:
    assert worked_before(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "it's my own",
        "for me",
        "just me",
        "no it's me",
        "me please",
        "nobody else",
        "it's mine",
        "I need it for myself",
        "it's my own request for access",
        "it's my own request for Larkspur Glen",
        "it's mine, for access",
    ],
)
def test_own_request_everyday_words_are_understood(text: str) -> None:
    assert own_request(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "it's not just me",
        "it's not mine",
        "just me and my manager",
        "for me and my manager",
        "it's me calling for a colleague",
        "can you tell me",
        "it's for Priya, can you do that for me",
        "it's for Priya and for me",
        "a friend of mine",
        "it's mine and for Priya",
        "my own request for a friend",
        "my own manager Priya",
        "I filled it in myself",
    ],
)
def test_own_request_other_words_are_not(text: str) -> None:
    assert own_request(text) is None


FRIDAY = date(2026, 11, 13)


@pytest.mark.parametrize(
    "text",
    [
        "by three pm this friday",
        "friday at three pm",
        "by three pm on the thirteenth",
        "november thirteenth at three pm",
        "by three pm on the 13th of november",
        "friday the thirteenth by three pm",
    ],
)
def test_clock_time_day_of_the_call_is_today(text: str) -> None:
    assert clock_time(text, FRIDAY) == "15:00"


@pytest.mark.parametrize(
    "text",
    [
        "by three pm next friday",
        "a week from friday at three pm",
        "monday at three pm",
        "by three pm on the thirteenth of december",
        "friday the twentieth by three pm",
        "by three pm tomorrow",
    ],
)
def test_clock_time_other_day_than_the_call_is_unclear(text: str) -> None:
    assert clock_time(text, FRIDAY) is None


@pytest.mark.parametrize("said", ["the twenty first", "the 21st", "november twenty one"])
def test_clock_time_late_date_of_the_call_is_today(said: str) -> None:
    assert clock_time(f"{said} by three pm", date(2026, 11, 21)) == "15:00"


def test_clock_time_thirtieth_on_the_thirtieth_is_today() -> None:
    assert clock_time("by three pm on the thirtieth", date(2026, 11, 30)) == "15:00"


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("the two of us and three others", 5),
        ("three others and the two of us", 5),
        ("two of us plus four colleagues", 6),
        ("there are two of us and three more people", 5),
        ("two of us on floor three", 2),
        ("two of us and three others with the same problem", 5),
        ("two of us and three others have it too", 5),
        ("its not working for two of us and three others", 5),
        ("it stopped working for two of us and three others", 5),
        ("okay two of us and three others", 5),
        ("two of us and three others can't get in", 5),
        ("two of us and three others here please", 5),
        ("two of us and three others are affected", 5),
    ],
)
def test_affected_count_people_beside_a_group_are_added(text: str, count: int) -> None:
    assert affected_count(text) == count


@pytest.mark.parametrize(
    "text",
    [
        "two of us and ten people upstairs",
        "two of us and maybe three others",
        "two of us and two or three others",
        "two of us and three others who are fine",
        "two of us and three others so five in total",
        "two of us and three others aren't affected",
        "two of us and three more people who are fine",
        "two of us and three others working fine",
        "two of us and three others don't have it",
        "two of us and three others maybe",
        "two of us and three others can't get in maybe",
        "two of us and three others can't be affected",
        "two of us and three others can't complain",
        "two of us and three others have it working",
        "two of us and three others have this fixed",
        "three others and the two of us aren't affected",
        "its fine for three others and the two of us",
        "it works for two of us and three others can't get in",
        "its working for two of us and three others can't get in",
        "its okay for two of us and three others can't get in",
        "there is no problem for two of us and three others can't get in",
    ],
)
def test_affected_count_people_who_may_not_belong_to_a_group_is_unclear(text: str) -> None:
    assert affected_count(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "no this has never happened before",
        "no it hasnt happened before",
        "no ive never had this problem before",
        "no first time this has happened",
        "yes this has happened before",
    ],
)
def test_worked_before_answer_about_the_fault_is_unclear(text: str) -> None:
    assert worked_before(text) is None


@pytest.mark.parametrize(
    ("text", "worked"),
    [
        ("yes it worked yesterday this has never happened before", True),
        ("yes this has never happened before", True),
        ("no never had access before", False),
        ("no i never used it before and this never happened", False),
        ("no i have never used it before", False),
    ],
)
def test_worked_before_answer_about_the_service_is_kept(text: str, worked: bool) -> None:
    assert worked_before(text) is worked


@pytest.mark.parametrize(
    "text",
    [
        "me and two others who are fine",
        "me and three others aren't affected",
        "it works for me and three others can't get in",
        "me and three colleagues who don't have it",
    ],
)
def test_affected_count_others_who_are_fine_is_unclear(text: str) -> None:
    assert affected_count(text) is None


@pytest.mark.parametrize(
    "text", ["me and two others everyone else is fine", "me and two others who can't get in"]
)
def test_affected_count_others_who_are_affected_are_counted(text: str) -> None:
    assert affected_count(text) == 3


# An answer to "do you need this by a certain time": an hour with no morning or afternoon.
WORKING_DAY = (8, 18)


@pytest.mark.parametrize(
    ("said", "time"),
    [
        ("my meeting is at three so before then", "15:00"),
        ("I need it before ten", "10:00"),
        ("by one", "13:00"),
        ("before 11", "11:00"),
        ("at twelve", "12:00"),
        ("by six", "18:00"),
        ("until about four", "16:00"),
    ],
)
def test_working_day_time_reads_an_hour_as_the_one_in_the_working_day(said: str, time: str) -> None:
    assert working_day_time(said, WORKING_DAY) == time


@pytest.mark.parametrize(
    "said",
    [
        "by seven",
        "in two hours",
        "before three or four",
        "at three and again at five",
        "before three tomorrow",
        "it is for three people",
        "not before three",
        "no rush",
    ],
)
def test_working_day_time_does_not_guess_at_anything_else(said: str) -> None:
    assert working_day_time(said, WORKING_DAY) is None


@pytest.mark.parametrize(
    ("said", "time"),
    [
        ("by ten this evening", "22:00"),
        ("at ten tonight", "22:00"),
        ("by nine at night", "21:00"),
        ("by three in the morning", "03:00"),
        ("before nine in the morning", "09:00"),
        ("by three this afternoon", "15:00"),
        ("by three o'clock in the afternoon", "15:00"),
    ],
)
def test_working_day_time_takes_the_part_of_the_day_the_caller_names(said: str, time: str) -> None:
    """The caller said which three they mean, so the working day does not decide."""
    assert working_day_time(said, WORKING_DAY) == time


@pytest.mark.parametrize(
    "said",
    [
        "by twelve at night",
        "by twelve in the morning",
        "this evening by ten",
        "good morning before three",
        "by three in the morning or the afternoon",
    ],
)
def test_working_day_time_with_a_part_of_the_day_it_cannot_place_is_not_guessed(said: str) -> None:
    assert working_day_time(said, WORKING_DAY) is None
