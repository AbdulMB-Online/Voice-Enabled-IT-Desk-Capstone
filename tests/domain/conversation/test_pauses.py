"""An opening said in pieces is read as one (VOI-29)."""

import pytest
from support.conversation import heard

from deskagent.contracts import HeardText
from deskagent.domain.conversation.pauses import joined


def test_joined_one_piece_is_left_as_it_is() -> None:
    piece = (heard("i need access", 0.4), heard("i knead access", 0.9))

    assert joined([piece]) == piece


def test_joined_nothing_said_is_nothing() -> None:
    assert joined([]) == ()


def test_joined_the_likeliest_guess_of_each_piece_comes_first() -> None:
    first = (heard("i knead access to", 0.2), heard("i need access to", 0.8))
    second = (heard("larkspur glen", 0.9), heard("lark spare glen", 0.45))

    assert joined([first, second]) == (
        heard("i need access to larkspur glen", 0.8),
        heard("i knead access to larkspur glen", 0.2),
        heard("i need access to lark spare glen", 0.4),
    )


@pytest.mark.parametrize("sure", [0.3, 0.9])
def test_joined_a_less_likely_guess_is_never_as_likely_as_the_first(sure: float) -> None:
    pieces: list[tuple[HeardText, ...]] = [
        (heard("i want a new request", sure), heard("i want an update", sure / 2)),
        (heard("please", 0.3),),
    ]

    first, *others = joined(pieces)

    assert max(other.confidence for other in others) < first.confidence


def test_joined_an_equally_likely_guess_stays_equally_likely() -> None:
    pieces = [(heard("a request", 0.5), heard("an update", 0.5)), (heard("please", 0.5),)]

    assert [guess.confidence for guess in joined(pieces)] == [0.5, 0.5]


def test_joined_pieces_the_recognizer_gave_no_confidence_are_kept() -> None:
    pieces = [(heard("hello", 0.0), heard("yellow", 0.0)), (heard("mail is down", 0.9),)]

    assert [guess.confidence for guess in joined(pieces)] == [0.0, 0.0]
