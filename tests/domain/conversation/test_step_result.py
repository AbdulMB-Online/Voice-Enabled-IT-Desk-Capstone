"""How a self-help step went, as the caller tells it (VOI-23). Rules first, then a model."""

import pytest
from support.conversation import heard

from deskagent.domain.conversation.step_result import (
    StepAnswer,
    StepWent,
    against_a_fix,
    how_it_went,
    others_have_it,
    says_it_fails,
)

SERVICE = frozenset({"huddle", "meetings"})


def went(*guesses: str) -> StepWent:
    return how_it_went([tuple(heard(guess) for guess in guesses)], SERVICE).went


@pytest.mark.parametrize(
    "text",
    [
        "yes",
        "yeah it is",
        "yes it works",
        "it's working again now",
        "Huddle Meetings works now, thank you",
        "great, that fixed it",
        "that did the trick",
        "it's sorted",
        "okay yes",
        "yes it does",
        "it does now",
        "it's working fine",
    ],
)
def test_how_it_went_plain_success_is_fixed(text: str) -> None:
    assert went(text) is StepWent.FIXED


@pytest.mark.parametrize(
    "text",
    [
        "no",
        "nope",
        "no sorry",
        "it's still doing it",
        "still broken",
        "it does not work",
        "that didn't help",
        "it didn't change anything",
        "no luck",
        "I get the same error",
        "it keeps dropping",
        "no, I still can't hear anybody",
        "it doesn't",
        "no it isn't",
        "it's not",
        "that didn't do it",
        "that hasn't done the trick",
        "it's not solved",
        "it stopped working again",
        "it's happening again",
        "no it isn't sorted",
    ],
)
def test_how_it_went_plain_failure_is_still_failing(text: str) -> None:
    assert went(text) is StepWent.STILL_FAILING


@pytest.mark.parametrize(
    "text",
    [
        "I can't find that",
        "I can't do that",
        "I'm not allowed to install anything",
        "I don't have admin rights",
        "I don't know how to do that",
        "I still can't find that",
        "I still can't do that",
        "no, I still couldn't find it",
        "I'm still not allowed to",
        "I still don't have admin rights",
    ],
)
def test_how_it_went_step_the_caller_cannot_do_is_could_not(text: str) -> None:
    assert went(text) is StepWent.COULD_NOT


@pytest.mark.parametrize(
    "text",
    [
        "I don't want to restart now",
        "I'd rather not",
        "I won't do that",
        "I'm not doing that",
        "I still don't want to",
        "I'm still not doing that",
    ],
)
def test_how_it_went_plain_refusal_is_told_apart(text: str) -> None:
    assert went(text) is StepWent.REFUSED


@pytest.mark.parametrize(
    "text",
    [
        "okay",
        "done",
        "I did that",
        "yes I did that",
        "yes done",
        "one moment",
        "hang on",
        "I'm still trying",
        "it's still restarting",
        "not yet",
        "I haven't done it yet",
        "let me try",
    ],
)
def test_how_it_went_nothing_about_the_problem_is_not_an_answer(text: str) -> None:
    assert went(text) is StepWent.NOT_SAID


@pytest.mark.parametrize(
    "text",
    [
        "it works but it's slow",
        "a bit better",
        "I think so",
        "I'm not sure",
        "I'm not sure it works",
        "yes it still fails",
        "no it works now",
        "it seems to work",
        "yes on my phone",
        "it worked before",
        "what do you mean",
        "the screen is asking for something",
        "is it working",
        "is that fixed",
        "sorry, does it work",
        "no longer broken",
        "it's not broken any more",
        "the error is not happening again",
        "it hasn't happened again",
        "it hasn't stopped working",
        "it has not gone wrong again",
        "it no longer keeps dropping",
        "I'm not getting the same error",
        "there's no error happening again",
        "yes please",
        "yes that's fine",
        "perfect",
        "great, thanks",
        "I still can't find my files",
        "it's still broken and I can't find that",
        "it's still broken and I don't want to restart",
    ],
)
def test_how_it_went_mixed_or_unknown_words_are_unclear(text: str) -> None:
    assert went(text) is StepWent.UNCLEAR


@pytest.mark.parametrize(
    "guesses",
    [("it's working now", "it's not working now"), ("it's not working now", "it's working now")],
)
def test_how_it_went_guesses_that_disagree_are_unclear(guesses: tuple[str, str]) -> None:
    assert went(*guesses) is StepWent.UNCLEAR


def test_how_it_went_guess_that_lost_a_word_does_not_undo_a_success() -> None:
    assert went("yes it's working now", "yes it's now") is StepWent.FIXED


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        (("okay", "yes it works"), StepWent.FIXED),
        (("no", "still broken"), StepWent.STILL_FAILING),
        (("yes", "but it's slow"), StepWent.UNCLEAR),
        (("yes", "I haven't tried it yet"), StepWent.NOT_SAID),
        (("yes", "one moment"), StepWent.NOT_SAID),
        (("still broken", "hang on"), StepWent.STILL_FAILING),
        ((), StepWent.NOT_SAID),
    ],
)
def test_how_it_went_utterances_have_to_agree(said: tuple[str, ...], expected: StepWent) -> None:
    assert how_it_went([(heard(text),) for text in said], SERVICE).went is expected


def test_how_it_went_any_guess_that_the_step_is_unfinished_stops_a_success() -> None:
    said = [(heard("yes"),), (heard("I have tried it"), heard("I haven't tried it yet"))]

    assert how_it_went(said, SERVICE).went is StepWent.NOT_SAID


@pytest.mark.parametrize(
    ("text", "more"),
    [("still broken", False), ("still broken and I moved to North Tower", True)],
)
def test_how_it_went_says_whether_more_was_said(text: str, more: bool) -> None:
    assert how_it_went([(heard(text),)], SERVICE) == StepAnswer(StepWent.STILL_FAILING, more)


@pytest.mark.parametrize(
    ("text", "against"),
    [
        ("lovely, all back to how it was", False),
        ("lovely, but it's slow", True),
        ("it is not right", True),
        ("no", True),
        ("I can't find it", True),
    ],
)
def test_against_a_fix_finds_words_that_deny_or_doubt_it(text: str, against: bool) -> None:
    assert against_a_fix([(heard("yes"), heard(text))]) is against


@pytest.mark.parametrize(
    "text",
    [
        "my colleague next to me has it as well",
        "wait, two others here have it now too",
        "it's not just me",
        "everyone here is seeing the same",
        "the people beside me have the same problem",
    ],
)
def test_others_have_it_more_people_are_found(text: str) -> None:
    assert others_have_it([(heard(text),)])


@pytest.mark.parametrize(
    "text",
    [
        "no it's still the same",
        "nobody else has it",
        "my colleagues are fine",
        "the others don't have it",
        "it works for everyone else",
        "just me",
    ],
)
def test_others_have_it_the_caller_alone_is_not(text: str) -> None:
    assert not others_have_it([(heard(text),)])


@pytest.mark.parametrize(
    ("text", "fails"),
    [
        ("no, it's still broken", True),
        ("it isn't solved", True),
        ("still doing it", True),
        ("no, it came back", True),
        ("no, the problem's back", True),
        ("no, it's back to normal", False),
        ("it's back", False),
        ("no, it's back, it's not working", True),
        ("no, the error is not happening again", False),
        ("no, it's back, but I do not want to do any more steps", False),
        ("no, it's back and I can't do that", False),
        ("no, it's still broken and I don't want to try more", False),
        ("no, it came back, it works now", False),
        ("no, I think it's back", False),
        ("no, it's back and I still don't want to do more", False),
        ("no, it's back, please stop", False),
        ("no, it's still broken, get me a person", False),
        ("no, it's still broken, no more steps", False),
        ("no, it stopped working again", True),
        ("no", False),
        ("no, leave it", False),
        ("yes", False),
        ("I'm not sure it works", False),
    ],
)
def test_says_it_fails_needs_more_than_a_bare_no(text: str, fails: bool) -> None:
    assert says_it_fails([(heard(text),)]) is fails


@pytest.mark.parametrize(
    "said",
    [
        (("no, it's back",), ("I'd rather not do any more",)),
        (("no, it's back", "yes, it's back"),),
    ],
    ids=["refused in a second breath", "guesses that disagree"],
)
def test_says_it_fails_hears_the_whole_reply(said: tuple[tuple[str, ...], ...]) -> None:
    assert not says_it_fails([tuple(heard(guess) for guess in guesses) for guesses in said])
