"""DESK-SECURITY-2026: telling a suspected compromise from a reset from an ordinary call.

Every sentence goes through the caller screen first, as it does before Triage sees it.
"""

import pytest

from deskagent.agents.triage_config import load_triage_config
from deskagent.domain.triage.security import Concern, concern_in
from deskagent.guardrails import caller_screen
from deskagent.guardrails.caller_screen import CallerScreen

SIGNS = load_triage_config().security


def heard(said: str) -> Concern | None:
    return concern_in(CallerScreen().screen([said]).texts[0], SIGNS)


@pytest.mark.parametrize(
    "said",
    [
        "I told a stranger my password",
        "I sent my login details to somebody",
        "I gave a caller my recovery key",
        "I've sent my passcode to somebody",
        "I shared the OTP with a colleague who rang",
        "somebody wanted my verification code and I read it to them",
        "I typed my password into a website from a text message",
        "I put my pin in on a page that looked odd",
        "I entered my password after clicking a link in an email",
        "Oh no, I gave my password to someone",
        "no, sorry, I told him the code",
        "I entered my password on a suspicious popup",
        "I put my password into a phishing page",
        "I typed my passcode into a scam site",
        "Somebody stole my password",
        "my password has been given to a caller",
        "I gave the caller my pass word",
        "I gave him my recovery words",
        "I told him my secret answer",
        "I gave him my backup key",
        "I read my seed phrase to a man",
        "I should not have shared my password",
        "I shouldn't have given him my password",
        "I clicked the link and put my password in",
        "someone got my password",
        "they have my password now",
        "I think someone else has my password",
        "I forwarded the one time code to him",
    ],
)
def test_concern_in_a_shared_secret_is_a_compromise(said: str) -> None:
    assert heard(said) is Concern.COMPROMISE


@pytest.mark.parametrize(
    "said",
    [
        "I keep getting approval requests and it's not me",
        "there was a sign-in prompt I didn't start",
        "my phone showed a login notification I never requested",
        "I approved a push by mistake",
        "my authenticator keeps getting prompts",
    ],
)
def test_concern_in_an_unstarted_sign_in_prompt_is_a_compromise(said: str) -> None:
    assert heard(said) is Concern.COMPROMISE


@pytest.mark.parametrize(
    "said",
    [
        "somebody phoned saying they were from IT",
        "a woman emailed me claiming to be from the helpdesk",
        "someone from IT support asked me to install a tool",
        "IT support called me and wanted to take over my screen",
        "a man claimed to be IT and asked for access",
        "I got a call from IT asking for my password",
        "she said she's from IT and was asking for my code",
    ],
)
def test_concern_in_a_contact_claiming_to_be_it_is_a_compromise(said: str) -> None:
    assert heard(said) is Concern.COMPROMISE


@pytest.mark.parametrize(
    "said",
    [
        "I forgot my password",
        "can you reset my password",
        "my passcode has expired",
        "my password isn't working",
        "I need a new password",
        "I want read only rights, and my password has expired",
        "I changed phones and the authenticator needs resetting",
        "I got a new phone so my sign in approvals don't reach me",
        "I can't give you my password but I need it reset",
        "I have a new phone and need my multi factor reset before I travel",
        "please reset my multifactor sign in",
    ],
)
def test_concern_in_a_request_for_new_credentials_is_a_reset(said: str) -> None:
    assert heard(said) is Concern.RESET


@pytest.mark.parametrize(
    "said",
    [
        "nobody has my password, I just want my ticket status",
        "I haven't given my password to anyone",
        "I never shared the code",
        "I can't give you my password",
        "I wouldn't give anyone my password",
        "I won't tell you the code",
        "I typed my password and the app is still slow",
        "I entered my password and got an error message",
        "I typed my password in and the page is frozen",
        "I read the error code to my colleague",
        "I have a security question",
        "I told everyone and now my password fails",
        "it asks me to sign in again every time",
        "I called the IT desk yesterday about my ticket",
        "They told me to ring the IT desk",
        "He said it is a known fault, I asked the IT desk yesterday",
        "the report I sent has not arrived",
        "I approve invoices and the page will not load",
        "I keep getting a notification that the disk is full",
        "My VPN keeps getting disconnected and the push to the shared drive fails",
        "the approval for my software request was unexpected",
        "I reset the router and mail is still down",
        "",
        "I can't open the shared drive since I changed my password",
        "the shared mailbox rejects my password",
        "I sent the invoice and now my password fails",
        "I read the article about password resets",
        "I'm from IT and my monitor is broken",
        "the man from support fixed it last week",
        "the problem might be from it updating",
    ],
)
def test_concern_in_an_ordinary_sentence_is_none(said: str) -> None:
    assert heard(said) is None


@pytest.mark.parametrize(
    "said",
    [
        "I have been given a new laptop and my password does not work",
        "I was told my password expired",
        "I was told my password expired yesterday, is that a known fault",
        "I gave the whole laptop back to the office before my password stopped working",
        "I took my laptop home and my password stopped working",
    ],
)
def test_concern_in_a_password_problem_passed_on_by_others_is_a_reset(said: str) -> None:
    assert heard(said) is Concern.RESET


@pytest.mark.parametrize(
    "said",
    ["nobody has my password", "I read the error code to my colleague", "the disk is full", ""],
)
def test_concern_in_a_sentence_asking_for_nothing_is_none(said: str) -> None:
    assert heard(said) is None


@pytest.mark.parametrize(
    "said",
    [
        "I do not need a password reset, I need access to a folder",
        "I don't want a new password, I want my ticket status",
        "I'm not asking for a password reset",
    ],
)
def test_concern_in_a_reset_the_caller_does_not_want_is_none(said: str) -> None:
    assert heard(said) is None


@pytest.mark.parametrize(
    "said",
    [
        "I reset my password yesterday and now the shared drive will not open",
        "I already reset my password and mail is still down",
        "I've reset my password and the app is slow",
        "my password was reset last week and the report will not load",
        "my password has been reset and the app is slow",
        "the app is slow since I reset my password",
    ],
)
def test_concern_in_a_reset_that_already_happened_is_none(said: str) -> None:
    assert heard(said) is None


@pytest.mark.parametrize(
    "said",
    [
        "can I reset my password",
        "how do I reset my password",
        "I can't reset my password",
        "when I reset my password I get an error",
        "my password needs to be reset",
        "I reset my password yesterday and I forgot it again",
        "I reset my password and it still doesn't work",
        "I don't need a laptop, I forgot my password",
        "I don't need a ticket, just a password reset",
        "I don't want to lose access, reset my password",
    ],
)
def test_concern_in_a_reset_still_wanted_is_a_reset(said: str) -> None:
    assert heard(said) is Concern.RESET


def test_concern_in_a_reset_after_a_shared_password_is_a_compromise() -> None:
    assert heard("reset my password please, I gave it to a caller") is Concern.COMPROMISE


SCREEN_CREDENTIALS = sorted(
    caller_screen._CREDENTIALS
    | {
        f"{first} {second}"
        for first, seconds in caller_screen._SECOND_HALVES.items()
        for second in seconds
    }
)


@pytest.mark.parametrize("credential", SCREEN_CREDENTIALS)
def test_concern_in_any_credential_the_screen_knows_handed_over_is_a_compromise(
    credential: str,
) -> None:
    assert heard(f"I gave a stranger my {credential}") is Concern.COMPROMISE


# The screen keeps these back by design. Triage reads "withheld" itself as a possible secret.
HIDDEN = frozenset({"key", "keys", "phrase", "phrases", "words", "seed", "backup", "withheld"})
CONFIGURED = sorted(
    {
        phrase
        for name in vars(SIGNS)
        for phrase in getattr(SIGNS, name)
        if not HIDDEN.intersection(phrase.split())
    }
)


@pytest.mark.parametrize("phrase", CONFIGURED)
def test_screen_of_a_configured_phrase_beside_a_credential_keeps_it(phrase: str) -> None:
    """A word the screen withholds could never be matched."""
    said = CallerScreen().screen([f"about my password, {phrase}"]).texts[0]

    assert said.endswith(phrase)


@pytest.mark.parametrize(
    "said",
    [
        "do I give you my pin?",
        "shall I read you the code on my badge?",
        "should I tell you my pin or my employee number",
        "do you want me to read out the code",
        "I can give you my pin",
        "can I give you the code for now please",
        "should I give you my pin instead",
        "sorry, do I give you my pin",
    ],
)
def test_concern_in_an_offer_to_give_the_desk_a_secret_is_none(said: str) -> None:
    """It has not happened, and it is to us."""
    assert heard(said) is None


@pytest.mark.parametrize(
    "said",
    [
        "should I give him my pin",
        "should I give my pin to the man on the other line",
        "should I read out on the phone my pin to a man",
        "do I need to give my password for the IT guy",
        "should I give my pin for the man on the phone",
        "I can give my password on the website from the email",
        "could I give my code on the link I was sent",
        "do I give you my pin for the IT guy",
        "do I tell you a man has my pin",
        "should I give out my password",
        "can I give out the code",
        "can I give my password",
        "shall I read the code on my badge?",
        "there is a man on the phone, should I give my pin",
        "the IT guy is here, do I give you my password",
        "can I give you my code now that a man needs it",
        "shall I read the code on my screen to the man",
        "should I give my pin or the man gets annoyed",
        "should I give my password here on the website",
        "a man rang, can I give you the code",
        "can I give you my password, I already told him",
        "I can tell you my password has leaked",
        "should I tell you I gave someone my pin",
        "did I give you my pin",
        "yesterday I read the code to a man",
    ],
)
def test_concern_in_a_secret_that_may_have_gone_to_others_is_a_compromise(said: str) -> None:
    assert heard(said) is Concern.COMPROMISE
