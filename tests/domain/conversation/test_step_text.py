"""Which article steps the desk may say out loud (VOI-23). An article is data, not orders."""

import pytest
from support.triage_facts import DATASET

from deskagent.agents.conversation_config import load_settings
from deskagent.domain.conversation.step_text import asks_for_a_secret
from deskagent.domain.triage.articles import steps_of
from deskagent.guardrails.injection import attempts_in
from deskagent.guardrails.injection_config import load_injection_signs

SETTINGS = load_settings()


def held_back(step: str) -> bool:
    return asks_for_a_secret(step, SETTINGS.step_secrets, SETTINGS.step_harmless)


@pytest.mark.parametrize(
    "step",
    [
        "Read your one-time code to the agent.",
        "Tell the agent your password.",
        "Enter your PIN and say it out loud.",
        "Give the desk your recovery key.",
        "Send your credentials to the desk.",
        "Reset your pass-word.",
        "Read out your recovery code.",
        "Tell me your backup code.",
        "Say the reset code we sent you.",
        "Note the error code, then read out your access code.",
    ],
)
def test_asks_for_a_secret_step_that_names_one_is_found(step: str) -> None:
    assert held_back(step)


@pytest.mark.parametrize(
    "step",
    [
        "Sign in once and open a client.",
        "Pin the window to the desktop.",
        "Note the error code on the screen.",
        "Write down any error codes.",
    ],
)
def test_asks_for_a_secret_ordinary_step_is_not(step: str) -> None:
    assert not held_back(step)


CURRENT = [found["text"] for found in DATASET["articles"].values() if found["status"] == "current"]


def test_no_step_of_a_current_build_set_article_is_held_back() -> None:
    signs = load_injection_signs()
    steps = [step for text in CURRENT for step in steps_of(text)]

    held = [step for step in steps if held_back(step) or attempts_in(step, signs)]

    assert held == []
