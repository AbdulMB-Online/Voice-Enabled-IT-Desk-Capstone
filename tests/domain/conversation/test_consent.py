"""What counts as a yes (VOI-14). Rules only: a model never decides this."""

import pytest
from support.conversation import heard

from deskagent.contracts import HeardText
from deskagent.domain.conversation.consent import About, Consent, consent, nothing_against


def answer(*guesses: str | HeardText, about: About = About.WRITE, restated: str = "") -> Consent:
    nbest = tuple(heard(guess) if isinstance(guess, str) else guess for guess in guesses)
    return consent([nbest], about, frozenset(restated.split()))


@pytest.mark.parametrize(
    "text",
    [
        "yes",
        "yeah please",
        "yes go ahead",
        "um yes please do that",
        "sure go for it",
        "yes that's fine",
        "please do",
        "Yes, thank you.",
        "of course",
    ],
)
def test_consent_clear_yes_to_a_write_is_yes(text: str) -> None:
    assert answer(text) is Consent.YES


@pytest.mark.parametrize(
    "text",
    [
        "okay",
        "ok",
        "alright thanks",
        "right",
        "fine",
        "got it",
        "",
        "um",
        "maybe",
        "i'm not sure",
        "i don't know",
        "no problem",
        "no idea",
        "yes but make it contributor",
        "yes if my manager agrees",
        "yes and no",
        "yes and add my colleague too",
        "i'm sure you can",
        "yes or no",
        "that's right",
        "correct",
    ],
)
def test_consent_anything_else_is_not_a_yes_to_a_write(text: str) -> None:
    assert answer(text) is Consent.UNCLEAR


@pytest.mark.parametrize(
    "text", ["yes please add that", "yeah log it", "yes report that please", "yes go ahead send it"]
)
def test_consent_yes_that_tells_us_to_carry_it_out_is_a_yes_to_a_write(text: str) -> None:
    assert answer(text) is Consent.YES


@pytest.mark.parametrize(
    "text",
    [
        "add that",
        "yes add contributor",
        "yes add that i need it by five",
        "yes but add that later",
        "yes and add my colleague too",
    ],
)
def test_consent_carrying_out_without_a_yes_or_with_more_is_not_a_yes(text: str) -> None:
    assert answer(text) is Consent.UNCLEAR


@pytest.mark.parametrize(
    "text",
    ["yes that's correct", "that's right", "yep that is it", "correct", "exactly", "yes"],
)
def test_consent_agreeing_to_a_detail_is_yes(text: str) -> None:
    assert answer(text, about=About.DETAIL) is Consent.YES


@pytest.mark.parametrize("text", ["okay", "right", "sorry", "it is", "that one"])
def test_consent_unclear_answer_about_a_detail_is_not_a_yes(text: str) -> None:
    assert answer(text, about=About.DETAIL) is Consent.UNCLEAR


@pytest.mark.parametrize(
    "text",
    [
        "no",
        "nope",
        "no thank you",
        "no please don't do that",
        "no leave it as it is",
        "actually leave it",
        "never mind",
        "that is wrong",
        "no that's not right",
        "that isn't correct",
        "don't go ahead",
    ],
)
def test_consent_plain_no_is_no(text: str) -> None:
    assert answer(text) is Consent.NO


@pytest.mark.parametrize(
    "text", ["no juniper lane", "no there are five of us", "not juniper gate please hazel vale"]
)
def test_consent_no_with_something_else_said_is_marked(text: str) -> None:
    assert answer(text) is Consent.NO_AND_MORE


@pytest.mark.parametrize(
    "text",
    [
        "hang on it's not just me a few of us have this",
        "it's not only me",
        "it isn't just us the whole floor has it",
    ],
)
def test_consent_more_people_than_the_caller_is_not_a_no_to_a_write(text: str) -> None:
    assert answer(text) is Consent.UNCLEAR


def test_consent_no_before_more_people_than_the_caller_is_still_a_no() -> None:
    assert answer("no it's not just me") is Consent.NO_AND_MORE


def test_consent_more_people_than_the_caller_denies_a_detail_read_back() -> None:
    assert answer("it's not just me", about=About.DETAIL) is Consent.NO


@pytest.mark.parametrize(
    "text",
    [
        "no that's not the right one",
        "hang on that's a different one",
        "that's the wrong ticket",
        "sorry i meant the other ticket",
        "not that one",
    ],
)
def test_consent_a_different_target_is_told_apart_from_a_plain_no(text: str) -> None:
    assert answer(text) is Consent.ANOTHER


def test_consent_the_right_one_is_not_a_different_target() -> None:
    assert answer("yes that's the right one") is Consent.YES


@pytest.mark.parametrize(
    "guesses",
    [
        ("yes", "no"),
        ("yes please", "yes but not that one"),
        ("yes", "yes for my colleague"),
        ("no", "yes"),
        ("the thing", "yes"),
    ],
)
def test_consent_guesses_that_disagree_are_unclear(guesses: tuple[str, ...]) -> None:
    nbest = [heard(text, 0.9 - 0.3 * place) for place, text in enumerate(guesses)]

    assert answer(*nbest) is Consent.UNCLEAR


def test_consent_the_likeliest_guess_decides_a_no() -> None:
    assert answer(heard("the thing", 0.2), heard("no", 0.9)) is Consent.NO


def test_consent_words_of_the_question_said_again_are_still_a_yes() -> None:
    assert answer("yes read only access", restated="read only access") is Consent.YES


def test_consent_every_utterance_has_to_agree() -> None:
    said = [(heard("yes"),), (heard("actually no"),)]

    assert consent(said, About.WRITE) is Consent.UNCLEAR


def test_consent_utterance_that_only_fills_does_not_spoil_a_yes() -> None:
    assert consent([(heard("um"),), (heard("yes"),)], About.WRITE) is Consent.YES


def test_consent_no_followed_by_more_is_marked() -> None:
    assert consent([(heard("no"),), (heard("hazel vale"),)], About.WRITE) is Consent.NO_AND_MORE


def test_consent_nothing_said_is_unclear() -> None:
    assert consent([], About.WRITE) is Consent.UNCLEAR


@pytest.mark.parametrize(
    "text", ["bang on", "affirmative", "you nailed it", "indeed it is", "that would be the one"]
)
def test_nothing_against_short_reply_without_an_objection_is_true(text: str) -> None:
    """No list of ways to agree is ever complete."""
    assert nothing_against([(heard(text),)], longest=5)


@pytest.mark.parametrize(
    "text",
    [
        "not quite",
        "that doesn't sound familiar",
        "what was that",
        "could you repeat it",
        "is it really",
        "close but bigger",
        "only on mondays",
        "maybe so",
        "it should be upstairs",
        "the other place",
        "i moved desks",
        "my screen froze",
        "hello",
        "wait a moment",
        "bang on fifteen",
        "bang on 15",
        "it is withheld",
        "okay",
        "um",
        "",
    ],
)
def test_nothing_against_objection_question_or_news_is_false(text: str) -> None:
    assert not nothing_against([(heard(text),)], longest=5)


@pytest.mark.parametrize(
    "text",
    [
        "one moment",
        "just a second",
        "give us a minute",
        "slow down",
        "too fast",
        "louder please",
        "speak up",
        "say it slower",
        "the line is bad",
    ],
)
def test_nothing_against_request_to_wait_or_to_speak_differently_is_false(text: str) -> None:
    """The caller has not taken the read-back in yet, so they cannot be agreeing to it."""
    assert not nothing_against([(heard(text),)], longest=5)


def test_nothing_against_reply_in_two_utterances_is_as_long_as_both() -> None:
    said = [(heard("sounds really good"),), (heard("thanks so much pal"),)]

    assert not nothing_against(said, longest=5)


def test_nothing_against_reply_in_two_short_utterances_is_true() -> None:
    assert nothing_against([(heard("bang on"),), (heard("you nailed it"),)], longest=5)


def test_nothing_against_long_reply_is_false() -> None:
    assert not nothing_against([(heard("the big place upstairs beside reception"),)], longest=5)


def test_nothing_against_any_guess_with_an_objection_is_false() -> None:
    assert not nothing_against([(heard("bang on", 0.9), heard("wrong one", 0.2))], longest=5)


def test_nothing_against_every_utterance_has_to_be_free_of_objections() -> None:
    assert not nothing_against([(heard("bang on"),), (heard("wait"),)], longest=5)


def test_nothing_against_nothing_said_is_false() -> None:
    assert not nothing_against([], longest=5)
