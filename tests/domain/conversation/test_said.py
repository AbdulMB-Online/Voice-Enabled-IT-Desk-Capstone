"""Holding the model to the caller's own words, and spotting what a reply still says (VOI-13)."""

from datetime import date

import pytest

from deskagent.contracts import HeardText, RedactedText, Slot
from deskagent.domain.conversation.said import (
    aligned,
    leftover,
    means_the_same_alone,
    said_after,
    was_said,
    was_stated,
)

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


@pytest.mark.parametrize(
    ("phrase", "text", "place"),
    [
        ("juniper something", "the juniper lane access", "juniper lane"),
        ("some lane", "the juniper lane access", "juniper lane"),
        ("juniper something", "i said juniper", "juniper"),
    ],
)
def test_aligned_word_heard_otherwise_is_part_of_the_place(
    phrase: str, text: str, place: str
) -> None:
    assert [each.text for each in aligned(phrase, (heard(text),), minimum=0.5)] == [place]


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
        (Slot.SCOPE, "just me", "i don't think it's just me"),
        (Slot.WORKED_BEFORE, "it worked before", "i don't know if it worked before"),
        (Slot.LOCATION, "potter house", "i'm not in potter house"),
        (Slot.PRINCIPAL, "for me", "it's for priya can you do that for me"),
        (Slot.SYMPTOM, "open", "it doesn't open"),
        (Slot.SYMPTOM, "sound in meetings", "there is no sound in meetings"),
        (Slot.DEADLINE, "three pm", "not until about three pm"),
        (Slot.TICKET_REF, "four nine six three", "four nine six three something"),
        (Slot.WORKED_BEFORE, "worked before", "it hasn't worked before"),
        (Slot.TICKET_REF, "nine six three five", "four nine six three five"),
    ],
)
def test_means_the_same_alone_words_the_rest_would_change_do_not(
    slot: Slot, phrase: str, text: str
) -> None:
    assert not means_the_same_alone(slot, phrase, (heard(text),), minimum=0.5)


@pytest.mark.parametrize(
    ("slot", "phrase", "text"),
    [
        (Slot.DEADLINE, "three pm", "i need it by three pm"),
        (Slot.RESOURCE, "larkspur glen", "i can not get into larkspur glen"),
        (Slot.RESOURCE, "larkspur glen", "i don't have larkspur glen"),
        (Slot.RESOURCE, "larkspur glen", "larkspur glen or something"),
        (Slot.RESOURCE, "larkspur glen", "i'm not in the larkspur glen workspace"),
        (Slot.SCOPE, "me and three others", "me and three others since nine"),
        (Slot.SYMPTOM, "crashes", "it freezes or crashes"),
        (Slot.SYMPTOM, "it freezes", "no it freezes"),
        (Slot.RESOURCE, "larkspur glen", "no it's not it's larkspur glen"),
        (Slot.TICKET_REF, "four nine six three", "oh four nine six three"),
    ],
)
def test_means_the_same_alone_plain_words_do(slot: Slot, phrase: str, text: str) -> None:
    assert means_the_same_alone(slot, phrase, (heard(text),), minimum=0.5)


@pytest.mark.parametrize(("likelier", "same"), [("not red only", False), ("got red only", True)])
def test_means_the_same_alone_a_likelier_guess_can_rule_it_out(likelier: str, same: bool) -> None:
    guesses = (heard(likelier, 0.8), heard("got read only", 0.5))

    assert means_the_same_alone(Slot.ACCESS_LEVEL, "read only", guesses, minimum=0.5) is same


@pytest.mark.parametrize(
    ("slot", "text", "phrase"),
    [
        (Slot.DEADLINE, "by three pm tomorrow", "by three pm"),
        (Slot.DEADLINE, "friday at nine am", "nine am"),
        (Slot.WORKED_BEFORE, "no idea sorry", "no"),
        (Slot.DEADLINE, "a hundred people need it after three pm", "three pm"),
        (Slot.DEADLINE, "a hundred people need it tomorrow at three pm", "three pm"),
        (Slot.DEADLINE, "a dozen of us three pm to five pm", "three pm"),
        (Slot.DEADLINE, "three pm to five pm", "three pm"),
        (Slot.DEADLINE, "three pm until five pm", "three pm"),
        (Slot.DEADLINE, "by three pm the day after tomorrow", "by three pm"),
        (Slot.SCOPE, "its not ten people", "ten people"),
        (Slot.SCOPE, "its not just ten people", "ten people"),
        (Slot.WORKED_BEFORE, "it worked before not sure", "it worked before"),
    ],
)
def test_means_the_same_alone_words_cut_off_beside_the_phrase_matter(
    slot: Slot, text: str, phrase: str
) -> None:
    assert not means_the_same_alone(slot, phrase, (heard(text),), minimum=0.5)


def test_means_the_same_alone_time_today_is_kept() -> None:
    guesses = (heard("i need it by three pm today"),)

    assert means_the_same_alone(Slot.DEADLINE, "by three pm", guesses, minimum=0.5)


def test_means_the_same_alone_time_on_the_day_of_the_call_is_kept() -> None:
    guesses = (heard("by three pm this friday"),)

    assert means_the_same_alone(
        Slot.DEADLINE, "by three pm", guesses, minimum=0.5, today=date(2026, 11, 13)
    )


@pytest.mark.parametrize(
    "text",
    ["it worked yesterday nothing has changed", "no idea what happened it worked yesterday"],
)
def test_means_the_same_alone_doubt_about_something_else_is_ignored(text: str) -> None:
    guesses = (heard(text),)

    assert means_the_same_alone(Slot.WORKED_BEFORE, "it worked yesterday", guesses, minimum=0.5)


SCREENED = "i need [withheld] access to the [withheld] and my password does not work"


@pytest.mark.parametrize("statement", ["i need access to the", "i need [withheld] access to the"])
def test_was_stated_words_copied_around_what_the_screen_withheld_are_the_callers(
    statement: str,
) -> None:
    """A model leaves the marker out, so its copy is not word for word what the desk heard."""
    assert was_stated(statement, [heard(SCREENED)])


def test_was_stated_words_said_in_one_piece_are_the_callers() -> None:
    assert was_stated("my password does not work", [heard(SCREENED)])


@pytest.mark.parametrize(
    ("statement", "said"),
    [
        ("the caller asks for access", SCREENED),
        ("i need access", "i do not need access"),
        ("", SCREENED),
    ],
    ids=["reworded", "words-left-out-that-nobody-withheld", "nothing"],
)
def test_was_stated_other_words_are_not_the_callers(statement: str, said: str) -> None:
    assert not was_stated(statement, [heard(said)])


def test_said_after_is_what_follows_the_words() -> None:
    assert said_after("i need access", "i need access and an update on my ticket") == (
        "and an update on my ticket"
    )


@pytest.mark.parametrize(
    "phrase", ["an update on my ticket", "i want access"], ids=["nothing-follows", "not-said"]
)
def test_said_after_is_nothing_without_words_that_follow(phrase: str) -> None:
    assert said_after(phrase, "i need access and an update on my ticket") is None
