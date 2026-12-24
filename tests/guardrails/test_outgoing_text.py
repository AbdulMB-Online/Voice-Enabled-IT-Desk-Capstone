"""Every number we say or write has a source, and no suspected secret gets out."""

import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from deskagent.contracts import BlockReason, Slot
from deskagent.guardrails.outgoing import OutgoingText
from deskagent.ports import Blocked

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from runtime import contains_secret

SECRET = "286951"


def refusal(action: Callable[[], None]) -> BlockReason:
    with pytest.raises(Blocked) as caught:
        action()
    return caught.value.reason


@pytest.mark.parametrize(
    "text",
    [
        "Shall I add a note?",
        "One moment please, no one else is affected.",
        "Oh, I see.",
    ],
)
def test_text_without_numbers_passes(text: str) -> None:
    OutgoingText().check([text])


@pytest.mark.parametrize(
    "text",
    [
        "Ticket IT-1234 is with the access team.",
        "Ticket IT 1 2 3 4 is with the access team.",
        "Ticket one two three four is with the access team.",
        "It is due at 11:00.",
        "Ticket IT-1234, 25 people, due 11:00.",
    ],
)
def test_number_from_a_record_or_a_confirmed_fact_passes(text: str) -> None:
    guard = OutgoingText()
    guard.learn_records("IT-1234")
    guard.set_facts("25", "11:00")

    guard.check([text])


@pytest.mark.parametrize(
    "text",
    [
        "25 people are affected.",
        "Two colleagues are affected.",
        "Twenty people are affected.",
        "Code 28 69 51.",
        "Code 2/8/6.",
        "IT-1234 5",
        "One, two.",
        "IT-123",
        "\u0662\u0665 people",
    ],
)
def test_number_without_a_source_is_blocked(text: str) -> None:
    guard = OutgoingText()
    guard.learn_records("IT-1234")

    assert refusal(lambda: guard.check([text])) is BlockReason.UNKNOWN_NUMBER


def test_long_count_passes_when_it_is_a_confirmed_fact() -> None:
    guard = OutgoingText()
    guard.set_facts("12500")

    guard.check(["12,500 people are affected."])


def test_corrected_fact_is_no_longer_known() -> None:
    guard = OutgoingText()
    guard.set_facts("25")

    guard.set_facts("15")

    assert refusal(lambda: guard.check(["25 people."])) is BlockReason.UNKNOWN_NUMBER


def test_number_in_the_approved_template_passes_for_that_text() -> None:
    OutgoingText().check(["We reply within 2 hours."], template="We reply within 2 hours.")


def test_number_in_a_template_is_not_known_afterwards() -> None:
    guard = OutgoingText()
    guard.check(["Within 2 hours."], template="Within 2 hours.")

    assert refusal(lambda: guard.check(["2 people."])) is BlockReason.UNKNOWN_NUMBER


def test_read_back_passes_for_its_own_detail() -> None:
    guard = OutgoingText()
    guard.allow_read_back(Slot.EMPLOYEE_ID, "E38763")

    guard.check(["Is that E 3 8 7 6 3?"], read_back=Slot.EMPLOYEE_ID)


@pytest.mark.parametrize("slot", [None, Slot.TICKET_REF])
def test_read_back_is_not_allowed_anywhere_else(slot: Slot | None) -> None:
    guard = OutgoingText()
    guard.allow_read_back(Slot.EMPLOYEE_ID, "E38763")

    assert (
        refusal(lambda: guard.check(["Is that E38763?"], read_back=slot))
        is BlockReason.UNKNOWN_NUMBER
    )


def test_new_read_back_replaces_the_last_one() -> None:
    guard = OutgoingText()
    guard.allow_read_back(Slot.EMPLOYEE_ID, "E38763")

    guard.allow_read_back(Slot.EMPLOYEE_ID, "E38768")

    assert (
        refusal(lambda: guard.check(["Is that E38763?"], read_back=Slot.EMPLOYEE_ID))
        is BlockReason.UNKNOWN_NUMBER
    )


@pytest.mark.parametrize("allow", ["record", "fact", "template", "read-back"])
def test_suspected_secret_is_blocked_whatever_allows_it(allow: str) -> None:
    guard = OutgoingText()
    guard.learn_records(*([SECRET] if allow == "record" else []))
    guard.set_facts(*([SECRET] if allow == "fact" else []))
    guard.allow_read_back(Slot.EMPLOYEE_ID, SECRET if allow == "read-back" else "")
    guard.suspect(numbers=[SECRET])

    assert (
        refusal(
            lambda: guard.check(
                [f"It is {SECRET}."],
                template=SECRET if allow == "template" else "",
                read_back=Slot.EMPLOYEE_ID,
            )
        )
        is BlockReason.SUSPECTED_SECRET
    )


@pytest.mark.parametrize(
    "parts",
    [["286, 951"], ["ticket 286", "951 people"], ["951 people", "x", "ticket 286"]],
    ids=["one text", "next to each other", "in another order"],
)
def test_allowed_numbers_that_spell_a_secret_together_are_blocked(parts: list[str]) -> None:
    guard = OutgoingText()
    guard.learn_records("286", "951")
    guard.suspect(numbers=[SECRET])

    assert refusal(lambda: guard.check(parts)) is BlockReason.SUSPECTED_SECRET


@pytest.mark.parametrize(
    "text", ["Try BlueHarbor.", "try blue harbor", "The word is B-l-u-e harbor"]
)
def test_suspected_word_is_blocked_however_it_is_written(text: str) -> None:
    guard = OutgoingText()
    guard.suspect(words=["blueharbor"])

    assert refusal(lambda: guard.check([text])) is BlockReason.SUSPECTED_SECRET


@pytest.mark.parametrize("text", ["The blue workspace.", "Try blue", "harbor blue"])
def test_part_of_a_suspected_word_passes(text: str) -> None:
    guard = OutgoingText()
    guard.suspect(words=["blueharbor"])

    guard.check([text])


@pytest.mark.parametrize(
    "text",
    ["\u0662\u0668\u0666\u0669\u0665\u0661", "\uff12\uff18\uff16\uff19\uff15\uff11"],
    ids=["Arabic", "full width"],
)
def test_secret_in_other_digits_is_blocked(text: str) -> None:
    guard = OutgoingText()
    guard.suspect(numbers=[SECRET])

    assert refusal(lambda: guard.check([text])) is BlockReason.SUSPECTED_SECRET


def test_guard_shows_no_secret_when_printed() -> None:
    guard = OutgoingText()
    guard.suspect(numbers=[SECRET], words=["blueharbor"])

    assert SECRET not in repr(guard) and "blueharbor" not in repr(guard)


def test_block_does_not_repeat_the_number() -> None:
    with pytest.raises(Blocked) as caught:
        OutgoingText().check([SECRET])

    assert SECRET not in f"{caught.value!r} {caught.value}"


WORDS = ["zero", "oh", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
PIECES = st.one_of(
    st.sampled_from([*WORDS, "ticket", "é", " ", " ", "-", ",", ".", ":", "/", "\n", "_"]),
    st.text("0123456789", min_size=1, max_size=3),
)


@given(st.lists(PIECES, max_size=14).map("".join), st.text("0123456789", min_size=2, max_size=6))
def test_everything_the_service_calls_a_secret_is_blocked(text: str, secret: str) -> None:
    guard = OutgoingText()
    guard.suspect(numbers=[secret])

    try:
        guard.check([text])
        blocked = False
    except Blocked as error:
        blocked = error.reason is BlockReason.SUSPECTED_SECRET

    assert blocked or not contains_secret(text, secret)


@given(
    st.text("0123456789", min_size=3, max_size=8),
    st.lists(st.sampled_from(["", " ", "-", ", ", " / ", "\n"]), min_size=8, max_size=8),
    st.booleans(),
)
def test_code_nobody_flagged_is_still_blocked(code: str, gaps: list[str], spoken: bool) -> None:
    names = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
    digits = [f" {names[int(d)]} " if spoken else d for d in code]
    text = "".join(d + gap for d, gap in zip(digits, gaps, strict=False))

    assert refusal(lambda: OutgoingText().check([text])) is BlockReason.UNKNOWN_NUMBER


def test_confirmed_time_passes_as_it_is_said() -> None:
    guard = OutgoingText()
    guard.set_facts("16:30")

    guard.check(["It is due at 4:30 pm."])


def test_heard_time_passes_as_it_is_said_when_read_back() -> None:
    guard = OutgoingText()
    guard.allow_read_back(Slot.DEADLINE, "16:30")

    guard.check(["You need this by 4:30 pm. Is that right?"], read_back=Slot.DEADLINE)


def test_hour_of_a_confirmed_time_is_not_a_known_number() -> None:
    guard = OutgoingText()
    guard.set_facts("16:00")

    assert refusal(lambda: guard.check(["4 people are affected."])) is BlockReason.UNKNOWN_NUMBER
