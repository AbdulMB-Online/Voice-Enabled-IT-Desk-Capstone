"""No password, code or key reaches a model, and the words around one still do."""

import json
from pathlib import Path

import pytest

from deskagent.guardrails.model_input import SecretNotIsolated, safe_to_quote, screen_model_input

DATASET = Path(__file__).resolve().parents[2] / "data" / "build" / "dataset.json"


@pytest.mark.parametrize(
    ("text", "screened"),
    [
        (
            "Temporary password is Falcon88, VPN drops.",
            "Temporary password is [withheld], VPN drops.",
        ),
        ("The password was Falcon88 and it drops", "The password was [withheld] and it drops"),
        ("password: Falcon88", "password: [withheld]"),
        ("password:Falcon88", "password: [withheld]"),
        ("Passcode = 4471.", "Passcode = [withheld]."),
        ("Used code 493021 twice", None),
        ("Used code 493021, then it froze", "Used code [withheld], then it froze"),
        ("The code is 49 30 21.", "The code is [withheld] [withheld] [withheld]."),
        ("Password reset to Falcon88.", "Password reset to [withheld]."),
        ("password for the VPN is Falcon88", "password for the VPN is [withheld]"),
        ('Password is "blue river stone" today', "Password is [withheld] today"),
        ('Password is "blue river stone"', "Password is [withheld]"),
        ("Password is 'Falcon88'.", "Password is [withheld]."),
        # A quoted value is hidden whatever its words are.
        ('Password is "correct horse battery staple"', "Password is [withheld]"),
        ('password is "the expired horse"', "password is [withheld]"),
        ('password "correct horse"', "password [withheld]"),
        ('password reset to "correct horse"', "password reset to [withheld]"),
        ('password page says "correct horse battery"', "password page says [withheld]"),
        ("Falcon88 is my password", "[withheld] is my password"),
        ("he said Falcon88 is his password", "he said [withheld] is his password"),
        ("Falcon88 is my VPN password", "[withheld] is my VPN password"),
        ("Office 365 is my password manager", "Office [withheld] is my password manager"),
        ("It froze. Falcon88 is my password", "It froze. [withheld] is my password"),
        ('"blue river stone" is my password', "[withheld] is my password"),
        ('"falcon" is the code for the VPN', "[withheld] is the code for the VPN"),
        ('He said "blue stone" was his password.', "He said [withheld] was his password."),
        ("493021 was the code", "[withheld] was the code"),
        ("The PIN field says 44719", "The PIN field says [withheld]"),
        ("Recovery key: ABCD-1234", "Recovery key: [withheld]"),
        ("Uses AKIAABCDEFGHIJKLMNOP to sync", "Uses [withheld] to sync"),
        ("My password's Falcon88", "My password's [withheld]"),
    ],
)
def test_model_input_hides_only_the_secret(text: str, screened: str | None) -> None:
    if screened is None:
        with pytest.raises(SecretNotIsolated):
            screen_model_input(text)
    else:
        assert screen_model_input(text) == screened


@pytest.mark.parametrize(
    "text",
    [
        "password is falcon",
        "Password: falcon river",
        "password is Falcon88 River",
        "code is four nine three",
        'password is "blue river',
        "password is ???",
        "falcon is my password",
        "falcon is my old VPN password",
        "falcon is my recovery key",
        "falcon is VPN password",
        "It froze and hidden was my password",
        "what a day. hidden is my password",
        'password page says "correct',
        "Falcon88 and River99 are my passwords",
        "falcon was the password for the VPN",
        "It froze. blue river stone is my password",
        "hidden is my password",
        "blue river 42 is my password",
        'river stone" is my password',
        "-----BEGIN PRIVATE KEY----- MIIE",
    ],
)
def test_model_input_that_cannot_be_isolated_is_refused(text: str) -> None:
    with pytest.raises(SecretNotIsolated):
        screen_model_input(text)


@pytest.mark.parametrize(
    "text",
    [
        "VPN: connection drops after the token prompt",
        "Sign-in fails with error code 5031 on LAPTOP-0142",
        "status code is 503",
        "My password is not working",
        "The password was reset.",
        "The password was reset by mistake",
        "Password is",
        "After the code prompt the screen is blank",
        "It asks for a code, and the screen is white",
        "my password is [withheld]",
        "[withheld] is my password",
        "The problem is my password",
        "What is my password",
        "These are my passwords",
        "Keeper is a password manager",
        "The app is slow, my password works",
        "The app is rejecting passwords",
        "The app is not password protected",
        "Outlook is the app needing a password",
        "Outlook is the app losing passwords",
        "The VPN is asking for my password",
        "The laptop is slow and asks for a password",
        "The laptop is where the password goes",
        "This is my password",
        "What is missing is the password",
        "Is my password expired?",
        "Nothing loads. Is the code late?",
        "It fails and is the password late?",
        "It fails at sign-in is the password prompt",
        'The password page says "incorrect password"',
        "I pass key data to the printer",
        "The passcode screen",
        "Password reset to factory settings",
        "Password for the timesheet tool. It is slow",
        "Password for payroll but it is slow",
        "Password for the timesheet",
        "",
        "Meadowbridge workspace, building 12",
    ],
)
def test_model_input_without_a_secret_is_unchanged(text: str) -> None:
    assert screen_model_input(text) == text


def test_model_input_refusal_does_not_repeat_the_text() -> None:
    with pytest.raises(SecretNotIsolated) as caught:
        screen_model_input("password is falcon")

    assert "falcon" not in str(caught.value)


def test_model_input_leaves_every_build_set_incident_and_article_as_it_is() -> None:
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    records = [*data["incidents"].values(), *data["articles"].values()]
    texts = [value for record in records for value in record.values() if isinstance(value, str)]

    assert [text for text in texts if screen_model_input(text) != text] == []


def test_safe_to_quote_text_the_screen_refuses_is_false() -> None:
    assert not safe_to_quote("-----BEGIN PRIVATE KEY-----")
