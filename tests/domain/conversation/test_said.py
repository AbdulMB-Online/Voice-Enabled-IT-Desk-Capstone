"""Holding the model to the caller's own words, and spotting what a reply still says (VOI-13)."""

import pytest

from deskagent.contracts import HeardText, RedactedText, Slot
from deskagent.domain.conversation.said import aligned, leftover, means_the_same_alone, was_said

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


def test_was_said_curly_apostrophe_is_the_same_word() -> None:
    assert was_said("it\u2019s freezing", (heard("it's freezing"),))


@pytest.mark.parametrize(
    ("slot", "phrase", "text"),
    [
        (Slot.DEADLINE, "three pm", "some time after three pm"),
        (Slot.DEADLINE, "three pm", "between two and three pm"),
        (Slot.ACCESS_LEVEL, "read only", "not read only"),
        (Slot.ACCESS_LEVEL, "read only", "i don't need read only"),
        (Slot.ACCESS_LEVEL, "contributor", "read only or contributor"),
        (Slot.RESOURCE, "larkspur glen", "larkspur glen or juniper lane"),
        (Slot.RESOURCE, "larkspur glen", "juniper lane instead of larkspur glen"),
        (Slot.SCOPE, "three", "me and three others by noon"),
        (Slot.SCOPE, "three", "everyone on floor three"),
        (Slot.SCOPE, "just me", "it's not just me"),
        (Slot.SYMPTOM, "open", "it doesn't open"),
        (Slot.WORKED_BEFORE, "worked before", "it hasn't worked before"),
        (Slot.TICKET_REF, "nine six three five", "four nine six three five"),
    ],
)
def test_means_the_same_alone_words_the_rest_would_change_do_not(
    slot: Slot, phrase: str, text: str
) -> None:
    assert not means_the_same_alone(slot, phrase, (heard(text),))


@pytest.mark.parametrize(
    ("slot", "phrase", "text"),
    [
        (Slot.DEADLINE, "three pm", "i need it by three pm"),
        (Slot.RESOURCE, "larkspur glen", "i can not get into larkspur glen"),
        (Slot.RESOURCE, "larkspur glen", "i don't have larkspur glen"),
        (Slot.RESOURCE, "larkspur glen", "larkspur glen or something"),
        (Slot.SCOPE, "me and three others", "me and three others since nine"),
        (Slot.SYMPTOM, "crashes", "it freezes or crashes"),
        (Slot.TICKET_REF, "four nine six three", "oh four nine six three"),
    ],
)
def test_means_the_same_alone_plain_words_do(slot: Slot, phrase: str, text: str) -> None:
    assert means_the_same_alone(slot, phrase, (heard(text),))
