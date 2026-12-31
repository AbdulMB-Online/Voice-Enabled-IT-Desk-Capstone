"""What a model's reading of a removal reason comes to (VOI-35)."""

import pytest

from deskagent.domain.removal import RemovalReply, WhoDecided, settled

REASON = "Dropped while old groups were  tidied away in spring"


def read(answer: str, words: str) -> WhoDecided:
    return settled(RemovalReply(answer=WhoDecided(answer), words=words), REASON)


@pytest.mark.parametrize("answer", ["owner", "not_owner"])
def test_settled_with_words_from_the_reason_is_the_answer(answer: str) -> None:
    assert read(answer, "old groups were tidied away") == answer


def test_settled_ignores_case_and_spacing_in_the_words() -> None:
    assert read("not_owner", " OLD groups  were tidied ") is WhoDecided.NOT_OWNER


@pytest.mark.parametrize(
    "words", ["", "  ", "the owner decided", "roups were tid", "[withheld]", "..."]
)
def test_settled_with_words_the_reason_does_not_have_is_unclear(words: str) -> None:
    """A model that cannot point to its evidence is not believed. Part of a word is not one."""
    assert read("owner", words) is WhoDecided.UNCLEAR


def test_settled_an_unclear_answer_stays_unclear_whatever_it_quotes() -> None:
    assert read("unclear", "tidied away") is WhoDecided.UNCLEAR
