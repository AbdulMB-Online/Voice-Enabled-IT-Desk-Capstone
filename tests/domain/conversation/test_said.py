"""Holding the model to the caller's own words, and spotting what a reply still says (VOI-13)."""

import pytest

from deskagent.contracts import HeardText, RedactedText, Slot
from deskagent.domain.conversation.said import aligned, leftover, was_said

FILLER = frozenset({"its", "the", "i", "and", "it", "by", "need", "of", "us", "in"})


def heard(text: str, confidence: float = 0.9) -> HeardText:
    return HeardText(text=RedactedText(text), confidence=confidence)


GUESSES = (heard("I need the juniper plane team", 0.6), heard("i need the juniper lane team", 0.5))


@pytest.mark.parametrize("phrase", ["juniper lane", "Juniper Plane", "the juniper lane team"])
def test_was_said_words_from_any_guess_are_accepted(phrase: str) -> None:
    assert was_said(phrase, GUESSES)


@pytest.mark.parametrize(
    "phrase", ["", "RES-988", "juniper team", "lane juniper", "plane team i need", "uniper lane"]
)
def test_was_said_words_nobody_said_in_that_order_are_refused(phrase: str) -> None:
    assert not was_said(phrase, GUESSES)


def test_aligned_phrase_from_one_guess_finds_its_place_in_the_others() -> None:
    assert aligned("juniper plane", GUESSES, minimum=0.7) == (
        heard("juniper plane", 0.6),
        heard("juniper lane", 0.5),
    )


def test_aligned_guess_without_anything_similar_is_left_out() -> None:
    guesses = (heard("juniper plane"), heard("something else"))

    assert aligned("juniper plane", guesses, minimum=0.7) == (heard("juniper plane"),)


@pytest.mark.parametrize(
    ("slot", "text", "used"),
    [
        (Slot.RESOURCE, "its the larkspur glen", ("larkspur", "glen")),
        (Slot.DEADLINE, "by four thirty pm", ()),
        (Slot.SCOPE, "three of us", ()),
        (Slot.EMPLOYEE_ID, "e double nine 4", ()),
        (Slot.SCOPE, "nobody around the computer", ()),
        (Slot.SCOPE, "in total three affected", ()),
        (Slot.LOCATION, "working in the potter house office", ("potter", "house")),
    ],
)
def test_leftover_reply_that_only_answers_leaves_nothing(
    slot: Slot, text: str, used: tuple[str, ...]
) -> None:
    assert leftover(slot, text, used, FILLER) == ()


@pytest.mark.parametrize(
    ("slot", "text", "used", "left"),
    [
        (
            Slot.RESOURCE,
            "larkspur glen and i need it by three pm",
            ("larkspur", "glen"),
            ("three", "pm"),
        ),
        (Slot.DEADLINE, "by three pm for the budget", (), ("for", "budget")),
    ],
)
def test_leftover_other_details_are_left(
    slot: Slot, text: str, used: tuple[str, ...], left: tuple[str, ...]
) -> None:
    assert leftover(slot, text, used, FILLER) == left


def test_aligned_long_phrase_still_finds_its_place_in_another_guess() -> None:
    phrase = " ".join(f"window freezes whenever somebody opens document {n}" for n in range(8))
    guesses = (heard(phrase), heard(phrase.replace("window", "widow", 1)))

    assert len(aligned(phrase, guesses, minimum=0.7)) == 2
