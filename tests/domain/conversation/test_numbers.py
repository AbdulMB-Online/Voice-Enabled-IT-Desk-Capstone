"""Numbers as callers say them (VOI-13)."""

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from deskagent.domain.conversation.numbers import digits_said, whole_numbers

DIGIT_NAMES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


@pytest.mark.parametrize(
    ("text", "digits"),
    [
        ("e seven nine five one zero", "79510"),
        ("seven nine five one oh", "79510"),
        ("E79510", "79510"),
        ("it 4 9 6 3", "4963"),
        ("IT-4963", "4963"),
        ("three double nine seven nine", "39979"),
        ("triple four two", "4442"),
        ("oh its four nine six three", "4963"),
        ("that one is four nine six three", "4963"),
    ],
)
def test_digits_said_one_number_is_read(text: str, digits: str) -> None:
    assert digits_said(text) == digits


@pytest.mark.parametrize(
    "text",
    [
        "",
        "i dont have the number",
        "oh",
        "that one",
        "four nine six three or four nine six two",
        "forty nine sixty three",
        "four nine hundred",
        "double",
        "seven nine double",
        "double glazing four two",
        "five one nine something",
        "something four two",
        "four two [withheld]",
    ],
)
def test_digits_said_unclear_number_is_not_guessed(text: str) -> None:
    assert digits_said(text) is None


def spelled_out(digits: str) -> str:
    return " ".join(DIGIT_NAMES[int(digit)] for digit in digits)


def heard_as(digits: str) -> str:
    """Eight digits whose halves match are a four-digit number said twice, on purpose."""
    return digits[:4] if len(digits) == 8 and digits[:4] == digits[4:] else digits


@given(st.text(alphabet="0123456789", min_size=2, max_size=8))
@example("1212")  # too short to have been said twice
@example("123123")
@example("00000000")
def test_digits_said_any_number_spelled_out_is_read_back(digits: str) -> None:
    assert digits_said(spelled_out(digits)) == heard_as(digits)


@given(st.text(alphabet="0123456789", min_size=4, max_size=4))
def test_digits_said_any_four_digits_said_twice_are_one_number(digits: str) -> None:
    assert digits_said(spelled_out(digits * 2)) == digits


@pytest.mark.parametrize(
    ("digits", "number"),
    [
        ("49634963", "4963"),
        ("00000000", "0000"),
        ("49634962", "49634962"),
        ("12345678", "12345678"),
    ],
    ids=["said twice", "all one digit, said twice", "last digit differs", "no repeat"],
)
def test_digits_said_eight_digits_are_halved_only_when_the_halves_match(
    digits: str, number: str
) -> None:
    assert digits_said(spelled_out(digits)) == number


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("just me", ()),
        ("three of us", (3,)),
        ("thirty nine others", (39,)),
        ("forty", (40,)),
        ("12 people", (12,)),
        ("two or three", (2, 3)),
        ("twenty twelve", (20, 12)),
    ],
)
def test_whole_numbers_each_number_is_read(text: str, numbers: tuple[int, ...]) -> None:
    assert whole_numbers(text) == numbers


@pytest.mark.parametrize("text", ["two hundred people", "a dozen of us", "a thousand"])
def test_whole_numbers_size_we_cannot_read_is_unclear(text: str) -> None:
    assert whole_numbers(text) is None
