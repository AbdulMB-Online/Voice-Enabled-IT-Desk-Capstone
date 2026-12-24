"""Credentials are taken out of what the caller said before anything else sees it."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from deskagent.guardrails.caller_screen import WITHHELD, CallerScreen
from deskagent.guardrails.numbers import DIGIT_WORDS


@pytest.mark.parametrize(
    "text",
    [
        "I can't save files in Larch Field",
        "my employee number is E38763",
        "it shows error code 500 in Larch Field",
        "ticket IT 1234 about the Harbor image",
    ],
)
def test_sentence_without_a_credential_is_unchanged(text: str) -> None:
    assert CallerScreen().screen([text]).texts == (text,)


@pytest.mark.parametrize(
    "text",
    [
        "I forgot my password",
        "can you reset my password please",
        "I gave them my password and the code",
        "my password is not working",
        "my password is expired",
        "someone from it called and asked for my code",
    ],
)
def test_sentence_that_only_mentions_a_credential_keeps_its_words(text: str) -> None:
    assert CallerScreen().screen([text]).texts == (text.lower(),)


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("my password is BlueHarbor", f"my password is {WITHHELD}"),
        ("my password is help me please", f"my password is {WITHHELD}"),
        ("the code was 286951", f"the code was {WITHHELD}"),
        ("the code they sent was two eight six nine", f"the code they sent was {WITHHELD}"),
        ("password: hunter2", f"password {WITHHELD}"),
        ("BlueHarbor is my password", f"{WITHHELD} is my password"),
        ("my password BlueHarbor please", f"my password {WITHHELD} please"),
        ("I read them the code 28 69 51", f"i read them the code {WITHHELD}"),
        ("my pass code is 4821", f"my pass code is {WITHHELD}"),
        ("my pass word is Harbor", f"my pass word is {WITHHELD}"),
        ("my password's Blue Harbor", f"my password's {WITHHELD}"),
    ],
)
def test_credential_value_is_withheld(said: str, kept: str) -> None:
    assert CallerScreen().screen([said]).texts == (kept,)


def test_value_given_in_the_next_sentence_is_withheld() -> None:
    screen = CallerScreen()
    screen.screen(["my password is"])

    assert screen.screen(["blue harbor seven"]).texts == (WITHHELD,)


def test_only_the_next_sentence_is_withheld() -> None:
    screen = CallerScreen()
    screen.screen(["my password is"])
    screen.screen(["blue harbor"])

    assert screen.screen(["I need Larch Field"]).texts == ("I need Larch Field",)


def test_every_hypothesis_is_screened_when_one_mentions_a_credential() -> None:
    screened = CallerScreen().screen(["my password is Harbor", "my passport is Harbor"])

    assert screened.texts == (f"my password is {WITHHELD}", f"my {WITHHELD} is {WITHHELD}")


def test_withheld_numbers_become_suspects() -> None:
    assert CallerScreen().screen(["the code was 28 69 51"]).numbers == ("286951",)


@pytest.mark.parametrize(
    "text",
    [
        "nobody has my password i am calling about ticket it one two eight nine",
        "i forgot my password and my employee number is e38763",
        "seven of us forgot the code",
        "i need my password in ten minutes",
        "someone asked for my one time code",
        "i need a new password a new one",
    ],
)
def test_number_that_is_clearly_something_else_is_kept(text: str) -> None:
    screened = CallerScreen().screen([text])

    assert (screened.texts, screened.numbers) == ((text,), ())


@pytest.mark.parametrize(
    "text",
    [
        "my code is ticket one two eight nine",
        "someone took my code and i told them it was one two eight nine",
        "the code one two eight nine",
        "the number was one two eight nine and that is my password",
    ],
)
def test_number_that_might_be_the_code_is_withheld_and_suspected(text: str) -> None:
    screened = CallerScreen().screen([text])

    assert ("eight" in screened.texts[0], screened.numbers) == (False, ("1289",))


def test_withheld_value_becomes_a_suspected_word() -> None:
    assert "blueharbor" in CallerScreen().screen(["my password is Blue Harbor"]).words


def test_name_withheld_for_caution_is_not_a_suspect() -> None:
    screened = CallerScreen().screen(["Larch Field says my password expired"])

    assert (screened.texts, screened.words) == ((f"{WITHHELD} says my password expired",), ())


def test_sentence_without_a_credential_suspects_nothing() -> None:
    screened = CallerScreen().screen(["my employee number is E38763"])

    assert (screened.found, screened.numbers, screened.words) == (False, (), ())


def test_screened_result_hides_the_suspects_when_printed() -> None:
    screened = CallerScreen().screen(["my password is BlueHarbor 286951"])

    assert "286951" not in repr(screened) and "blueharbor" not in repr(screened).lower()


@given(st.from_regex(r"[a-z]{3,8}[0-9]{2,6}", fullmatch=True))
def test_made_up_password_never_survives(password: str) -> None:
    said = [f"my password is {password}", f"{password} is my password", f"password {password}"]

    assert all(password not in CallerScreen().screen([text]).texts[0] for text in said)


@pytest.mark.parametrize(
    "said", ["my code is two eight six nine", "my code is 2 8 6 9", "my code is twenty eight"]
)
def test_the_parts_of_a_spoken_number_are_not_suspects_on_their_own(said: str) -> None:
    words = CallerScreen().screen([said]).words

    assert not {"two", "eight", "six", "nine", "twenty", "2", "8", "6", "9"} & set(words)


def test_a_password_that_mixes_letters_and_digits_is_a_suspect() -> None:
    assert "harbor7" in CallerScreen().screen(["my password is harbor7 thanks"]).words


# "key", "phrase", "words" and "backup" are not on the ordinary-word list, so they are hidden too.
@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("Recovery key: ABCD-EFGH-1234-5678", f"recovery {WITHHELD}"),
        ("my recovery key is bluebird harbor", f"my recovery {WITHHELD} is {WITHHELD}"),
        ("the recovery phrase is apple river stone", f"the recovery {WITHHELD} is {WITHHELD}"),
        ("my recovery words are apple river stone", f"my recovery {WITHHELD} are {WITHHELD}"),
        ("the seed phrase is apple river stone", f"the {WITHHELD} is {WITHHELD}"),
        ("my backup key is ABCD EFGH", f"my {WITHHELD} is {WITHHELD}"),
        ("my security answer is Rover", f"my security answer is {WITHHELD}"),
        (
            "the answer to my security question is Rover",
            f"the answer to my security question is {WITHHELD}",
        ),
    ],
)
def test_recovery_secret_is_withheld(said: str, kept: str) -> None:
    assert CallerScreen().screen([said]).texts == (kept,)


@pytest.mark.parametrize(
    "text",
    [
        "the enter key is stuck on my laptop",
        "i pressed the windows key and nothing happens",
        "i got no answer from the Harbor team",
        "the recovery screen appears at startup",
    ],
)
def test_key_or_answer_that_is_not_a_recovery_secret_is_unchanged(text: str) -> None:
    assert CallerScreen().screen([text]).texts == (text,)


@pytest.mark.parametrize(
    "text",
    [
        "i have a security question is it normal to get a sign in prompt i did not start",
        "my security question is whether the vpn client is approved",
    ],
)
def test_ordinary_security_question_is_unchanged(text: str) -> None:
    assert CallerScreen().screen([text]).texts == (text,)


def test_answer_to_a_recovery_question_is_withheld() -> None:
    said = "the answer to my recovery question is Rover"

    assert CallerScreen().screen([said]).texts == (
        f"the answer to my recovery question is {WITHHELD}",
    )


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("my pin two two two two", f"my pin {WITHHELD}"),
        ("the code two seven two four two two", f"the code {WITHHELD}"),
        ("I gave him the code two", f"i gave him the code {WITHHELD}"),
        ("the code seven two factor", f"the code {WITHHELD} factor"),
    ],
)
def test_two_in_a_spoken_code_is_withheld(said: str, kept: str) -> None:
    assert CallerScreen().screen([said]).texts == (kept,)


def test_two_factor_beside_a_credential_is_kept() -> None:
    said = "i forgot my password and the two factor prompt fails"

    screened = CallerScreen().screen([said])

    assert (screened.texts, screened.numbers) == ((said,), ())


@pytest.mark.parametrize("digit", sorted(DIGIT_WORDS))
def test_a_digit_repeated_as_a_code_is_withheld(digit: str) -> None:
    said = f"my pin {digit} {digit} {digit} {digit}"

    assert CallerScreen().screen([said]).texts == (f"my pin {WITHHELD}",)
