"""Choosing which catalog name a caller meant (VOI-13)."""

from difflib import SequenceMatcher

import pytest
from hypothesis import given
from hypothesis import strategies as st

from deskagent.contracts import HeardText, RedactedText
from deskagent.domain.conversation import names
from deskagent.domain.conversation.config import NameSearch
from deskagent.domain.conversation.names import (
    Candidate,
    closest_run,
    named_by_one_word,
    rank,
    says_only,
    sharing_a_word,
    similarity,
)

GLEN = Candidate("RES-1", "Larkspur Glen")
PIER = Candidate("RES-2", "Larkspur Pier")
LANE = Candidate("RES-3", "Juniper Lane")
PLANE = Candidate("RES-4", "Juniper Plane")


def heard(text: str, confidence: float = 0.9) -> HeardText:
    return HeardText(text=RedactedText(text), confidence=confidence)


@pytest.mark.parametrize(
    "text",
    ["larkspur glen", "Larkspur Glen", "lark spur glen", "its called larkspur glen please"],
)
def test_similarity_name_said_in_full_is_one(text: str) -> None:
    assert similarity(text, "Larkspur Glen") == 1.0


@pytest.mark.parametrize("text", ["", "   ", "?!"])
def test_similarity_nothing_said_is_zero(text: str) -> None:
    assert similarity(text, "Larkspur Glen") == 0.0


def test_similarity_name_without_letters_is_zero() -> None:
    assert similarity("larkspur glen", "--") == 0.0


@given(st.text(max_size=40), st.text(max_size=20))
def test_similarity_any_text_stays_between_zero_and_one(text: str, name: str) -> None:
    assert 0.0 <= similarity(text, name) <= 1.0


def test_rank_misheard_name_puts_the_closest_first() -> None:
    ranked = rank((heard("lark spare glen is the one"),), (PIER, GLEN), minimum=0.5)

    assert [match.key for match in ranked] == ["RES-1", "RES-2"]


def test_rank_sound_alike_in_a_later_guess_is_kept_as_runner_up() -> None:
    guesses = (heard("juniper plane", 0.65), heard("juniper lane", 0.55))

    assert [match.key for match in rank(guesses, (LANE, PLANE), minimum=0.5)] == ["RES-4", "RES-3"]


def test_rank_clear_match_in_a_later_guess_beats_a_poor_first_guess() -> None:
    guesses = (heard("lock spa again", 0.6), heard("larkspur glen", 0.55))

    assert rank(guesses, (GLEN,), minimum=0.7)[0].score == pytest.approx(0.55)


def test_rank_low_confidence_exact_match_still_passes_the_minimum() -> None:
    assert len(rank((heard("larkspur glen", 0.2),), (GLEN,), minimum=0.7)) == 1


def test_rank_nothing_similar_enough_is_empty() -> None:
    assert rank((heard("the printer is broken"),), (GLEN, LANE), minimum=0.7) == ()


def test_rank_equal_scores_are_ordered_by_key() -> None:
    twin = Candidate("RES-0", "Larkspur Glen")

    ranked = rank((heard("larkspur glen"),), (GLEN, twin), minimum=0.7)

    assert [match.key for match in ranked] == ["RES-0", "RES-1"]


def test_rank_longer_name_said_in_full_beats_the_name_inside_it() -> None:
    inner, whole = Candidate("SVC-1", "Client Ledger"), Candidate("SVC-2", "Client Ledger Archive")

    ranked = rank((heard("client ledger archive"),), (inner, whole), minimum=0.7)

    assert [match.key for match in ranked] == ["SVC-2", "SVC-1"]


LONG = "when i open the workspace this morning it shows a grey screen then freezes"


@pytest.mark.parametrize(
    ("text", "place"),
    [
        (f"hello there {LONG} thanks", LONG),
        (f"hello there {LONG.replace('grey', 'great')} thanks", LONG.replace("grey", "great")),
        (f"so {LONG.replace('shows a', 'shows me a')} ok", LONG.replace("shows a", "shows me a")),
        (f"so {LONG.replace('when', 'then')} ok", LONG.replace("when", "then")),
    ],
)
def test_closest_run_long_phrase_is_found_in_place(text: str, place: str) -> None:
    assert closest_run(text, LONG)[0] == tuple(place.split())


def test_closest_run_long_phrase_nobody_said_fits_nothing() -> None:
    assert closest_run("mail is down", LONG)[1] == 0


def test_closest_run_long_phrase_takes_few_comparisons(monkeypatch: pytest.MonkeyPatch) -> None:
    """Comparing it with every run of words took seconds, which held up every other call."""
    made = []

    class Counted(SequenceMatcher[str]):
        def ratio(self) -> float:
            made.append(1)
            return super().ratio()

    monkeypatch.setattr(names, "SequenceMatcher", Counted)
    text = " ".join(f"{word}{n}" for n in range(10) for word in LONG.split())

    closest_run(f"well {text} thanks", text)

    assert len(made) <= 4


SEARCH = NameSearch(minimum_similarity=0.7, filler_words=frozenset({"the"}), maximum_searches=40)


def sharing(text: str, *candidates: Candidate) -> list[str]:
    return [match.key for match in sharing_a_word((heard(text),), candidates, SEARCH)]


def test_sharing_a_word_one_word_of_several_names_gives_them_all() -> None:
    """ "Juniper" names no workspace, and is still about one."""
    assert sharing("juniper", GLEN, LANE, PLANE) == ["RES-3", "RES-4"]


@pytest.mark.parametrize("text", ["plain", "junipers", "lark spurs"])
def test_sharing_a_word_misheard_word_of_a_name_counts(text: str) -> None:
    assert sharing(text, GLEN, PLANE) != []


def test_sharing_a_word_nothing_like_a_name_gives_none() -> None:
    assert sharing("bang on", GLEN, LANE, PLANE) == []


def test_sharing_a_word_filler_word_of_a_name_does_not_count() -> None:
    assert sharing("the", Candidate("RES-9", "The Annex")) == []


def test_sharing_a_word_any_guess_counts() -> None:
    guesses = (heard("bang on", 0.9), heard("lane", 0.2))

    assert [match.key for match in sharing_a_word(guesses, (LANE,), SEARCH)] == ["RES-3"]


VPN = Candidate("SVC-1", "Remote Access VPN")
MAIL = Candidate("SVC-2", "Staff Mail")
DIARY = Candidate("SVC-3", "Team Diary")
BOOKING = Candidate("SVC-4", "Diary Booking")
FILLER = frozenset({"its", "the"})


def test_named_by_one_word_is_the_one_name_that_holds_a_word_that_was_said() -> None:
    """A caller says "the vpn", not the whole name."""
    found = named_by_one_word((heard("its the vpn"),), (VPN, MAIL), FILLER)

    assert [match.key for match in found] == ["SVC-1"]


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ("its the diary", "two names hold the word"),
        ("its the printer", "no name holds the word"),
        ("the vpn and the mail", "words of two names"),
        ("its the", "only words that say nothing"),
        ("its not the vpn", "the word is ruled out"),
        ("the vpn or printing", "the word is one side of a choice"),
    ],
)
def test_named_by_one_word_is_nothing_when_no_one_name_is_meant(said: str, why: str) -> None:
    assert named_by_one_word((heard(said),), (VPN, MAIL, DIARY, BOOKING), FILLER) == ()


NOTHING = frozenset({"um", "hello", "the"})


@pytest.mark.parametrize("said", ["um hello the vpn", "the vpn", "Um, hello... the VPN."])
def test_says_only_the_words_used_and_words_that_say_nothing_is_true(said: str) -> None:
    assert says_only((HeardText(text=RedactedText(said), confidence=0.6),), {"vpn"}, NOTHING)


@pytest.mark.parametrize("said", ["the vpn will not load", "hello i need the vpn", "hello"])
def test_says_only_with_another_word_or_without_the_words_used_is_false(said: str) -> None:
    assert not says_only((HeardText(text=RedactedText(said), confidence=0.6),), {"vpn"}, NOTHING)


def test_says_only_every_guess_has_to_say_nothing_else() -> None:
    guesses = (
        HeardText(text=RedactedText("um hello the vpn"), confidence=0.6),
        HeardText(text=RedactedText("um hello the vpn dropped"), confidence=0.5),
    )

    assert not says_only(guesses, {"vpn"}, NOTHING)
