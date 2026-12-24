"""Details spoken in the build set are read as its call scripts accept, or not at all (VOI-13)."""

from collections.abc import Callable

import pytest
from support.spoken_answers import DATASET, SpokenAnswer, plain, spoken_answers

from deskagent.domain.conversation.details import access_level, affected_count, clock_time
from deskagent.domain.conversation.numbers import digits_said


def _level(text: str) -> str | None:
    return access_level(text, minimum=0.85)


def _count(text: str) -> str | None:
    count = affected_count(text)
    return None if count is None else str(count)


READERS: dict[str, Callable[[str], str | None]] = {
    "employee_id": digits_said,
    "ticket_ref": digits_said,
    "scope": _count,
    "deadline": clock_time,
    "access_level": _level,
}
# Scenarios about a wrong or missing first answer, which the read-back or the caller puts right.
WRONG_ON_PURPOSE = {
    "employee_id": ("V03", "V04", "V13"),  # misheard, or only part of the number
    "ticket_ref": ("S04", "S05", "S06", "S15"),  # the same, or the caller has no number
    "scope": ("C03", "C04"),  # "just me", until the caller hears otherwise
}


def _typology(answer: SpokenAnswer) -> str:
    return str(DATASET["scripts"][answer.call_id]["typology"])[:3]


ANSWERS = {
    slot: [
        answer
        for answer in spoken_answers(slot)
        if answer.accepted and _typology(answer) not in WRONG_ON_PURPOSE.get(slot, ())
    ]
    for slot in READERS
}


def _read(slot: str, answer: SpokenAnswer) -> str | None:
    best = max(answer.guesses, key=lambda guess: guess.confidence)
    return READERS[slot](best.text)


@pytest.mark.parametrize("slot", READERS)
def test_details_build_set_answers_are_read_as_accepted(slot: str) -> None:
    wrong = {
        (answer.call_id, answer.ask, answer.guesses[0].text): read
        for answer in ANSWERS[slot]
        if (read := _read(slot, answer)) is None or plain(read) not in answer.accepted
    }

    assert wrong == {}
