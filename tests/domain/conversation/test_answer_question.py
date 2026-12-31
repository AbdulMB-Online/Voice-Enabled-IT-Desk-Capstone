"""What a model's reading of an unfamiliar answer comes to, once code has checked it (VOI-36)."""

import pytest

from deskagent.contracts import HeardText, RedactedText, Slot
from deskagent.domain.conversation.answer_question import (
    AnswerQuestion,
    AnswerRead,
    says_unclear,
    settled,
)

SERVICES = ("Staff Mail", "Team Calendar")


def question(asked: Slot, *said: str) -> AnswerQuestion:
    """Each thing the caller said, heard one way."""
    return AnswerQuestion(
        asked=asked,
        question="?",
        said=tuple((HeardText(text=RedactedText(text), confidence=0.9),) for text in said),
        services=SERVICES if asked is Slot.SERVICE else (),
    )


def checked(asked: Slot, said: str, value: str) -> str | None:
    return settled(AnswerRead(value=value), question(asked, said))


@pytest.mark.parametrize(
    ("asked", "said", "value", "kept"),
    [
        (Slot.SCOPE, "me and the pair behind me", "3", "3"),
        (Slot.SCOPE, "me and the pair behind me", " 3 ", "3"),
        (Slot.SERVICE, "my inbox", "Staff Mail", "Staff Mail"),
        (Slot.SERVICE, "my inbox", "staff mail", "Staff Mail"),
        (Slot.PRINCIPAL, "it belongs to priya nair", "priya nair", "priya nair"),
        (Slot.PRINCIPAL, "it belongs to priya nair", "Priya", "Priya"),
    ],
)
def test_settled_value_that_passes_its_check_is_kept(
    asked: Slot, said: str, value: str, kept: str
) -> None:
    assert checked(asked, said, value) == kept


@pytest.mark.parametrize("value", ["unclear", "0", "-2", "three", "2.5", "about 4", "99999", "٣"])
def test_settled_count_that_is_no_plain_number_of_people_is_dropped(value: str) -> None:
    assert checked(Slot.SCOPE, "me and the pair behind me", value) is None


@pytest.mark.parametrize(
    "value", ["none", "Staff", "SVC-1", "Payroll", "Staff Mail, Team Calendar"]
)
def test_settled_service_that_is_not_on_the_list_is_dropped(value: str) -> None:
    assert checked(Slot.SERVICE, "my inbox", value) is None


def test_settled_service_listed_twice_is_dropped() -> None:
    """Two records with one name cannot be told apart."""
    asked = question(Slot.SERVICE, "my inbox").model_copy(update={"services": ("Mail", "mail")})

    assert settled(AnswerRead(value="Mail"), asked) is None


@pytest.mark.parametrize("value", ["none", "sam osei", "nair priya", "riya", "..."])
def test_settled_person_the_caller_did_not_say_is_dropped(value: str) -> None:
    assert checked(Slot.PRINCIPAL, "it belongs to priya nair", value) is None


def test_settled_person_in_an_answer_that_also_says_it_is_their_own_is_dropped() -> None:
    """The rules find it unclear whose it is, and the model does not get to choose."""
    assert checked(Slot.PRINCIPAL, "my own ticket in priyas name", "priyas") is None


def test_settled_part_of_a_longer_number_is_dropped() -> None:
    assert (
        checked(Slot.PRINCIPAL, "the one with four one seven seven two", "four one seven") is None
    )


@pytest.mark.parametrize(
    "said",
    [
        "six no wait seven in the pod",
        "a trio actually make that a quartet",
        "a trio i mean a quartet",
        "a pair or a trio",
        "maybe a trio",
        "im not certain a trio",
        "it is not a trio",
        "a trio except one of them",
        "a trio scratch that",
        "a trio sorry a quartet",
        "a trio oops a quartet",
        "a trio my mistake a quartet",
        "a trio perhaps",
        "possibly a trio",
        "probably a trio",
        "not just a trio",
        "not only our trio",
        "its not just us three",
        "more than a trio",
        "a dozen not counting a trio",
    ],
)
def test_settled_answer_that_corrects_denies_or_doubts_itself_is_dropped(said: str) -> None:
    assert checked(Slot.SCOPE, said, "3") is None


def test_settled_answer_doubted_in_a_later_utterance_is_dropped() -> None:
    asked = question(Slot.SCOPE, "a trio", "no wait")

    assert settled(AnswerRead(value="3"), asked) is None


def test_settled_answer_doubted_in_a_less_likely_guess_is_dropped() -> None:
    guesses = tuple(
        HeardText(text=RedactedText(text), confidence=sure)
        for text, sure in (("a trio", 0.9), ("not a trio", 0.4))
    )
    asked = question(Slot.SCOPE, "a trio").model_copy(update={"said": (guesses,)})

    assert settled(AnswerRead(value="3"), asked) is None


@pytest.mark.parametrize(
    "said",
    [
        "no its me and the pair behind me",  # an answer to being asked again
        "not just me the pair behind me too",
        "me and the pair behind me we cant open it",
        "me and the pair behind me or so",
        "the pair behind me not counting me",
        "not only my laptop the pair behind me too",
        "sorry me and the pair behind me",
        "um sorry me and the pair behind me",
        "me and the pair behind me sorry about this",
    ],
)
def test_settled_no_that_is_not_about_the_answer_leaves_it(said: str) -> None:
    assert checked(Slot.SCOPE, said, "3") == "3"


@pytest.mark.parametrize(
    ("asked", "value", "unclear"),
    [
        (Slot.SCOPE, "unclear", True),
        (Slot.SCOPE, " Unclear", True),
        (Slot.SCOPE, "3", False),
        (Slot.SERVICE, "none", False),
        (Slot.PRINCIPAL, "unclear", False),
    ],
)
def test_says_unclear_only_of_a_count(asked: Slot, value: str, unclear: bool) -> None:
    """Only a count can be asked for again roughly."""
    assert says_unclear(AnswerRead(value=value), asked) is unclear
