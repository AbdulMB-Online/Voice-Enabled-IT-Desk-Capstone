"""Security concerns and resets are told apart on every need in the build set (VOI-23).

Each sentence passes through the caller screen first, because that is all Triage ever sees.
"""

from typing import Any

import pytest
from support.triage_facts import DATASET

from deskagent.agents.triage_config import load_triage_config
from deskagent.domain.triage.security import Concern, concern_in
from deskagent.guardrails.caller_screen import CallerScreen

SIGNS = load_triage_config().security
EXPECTED = {"compromise": Concern.COMPROMISE, "credential_reset": Concern.RESET}


def screened(text: str) -> str:
    return CallerScreen().screen([text]).texts[0]


def openings(script: dict[str, Any]) -> list[str]:
    spoken = [script["opening"], script.get("interrupt") or []]
    return [screened(said[0]["text"]) for said in spoken if said]


CONCERNS = [
    (call_id, need["need"])
    for call_id, script in DATASET["scripts"].items()
    for need in script["truth"]["needs"]
    if need["need"] in EXPECTED
]
ORDINARY = [
    call_id
    for call_id, script in DATASET["scripts"].items()
    if not any(need["need"] in EXPECTED for need in script["truth"]["needs"])
]


@pytest.mark.parametrize(("call_id", "need"), CONCERNS)
def test_concern_in_a_security_opening_is_the_kind_the_caller_has(call_id: str, need: str) -> None:
    found = {concern_in(said, SIGNS) for said in openings(DATASET["scripts"][call_id])}

    assert EXPECTED[need] in found


@pytest.mark.parametrize("call_id", ORDINARY)
def test_concern_in_an_ordinary_call_is_none(call_id: str) -> None:
    script = DATASET["scripts"][call_id]
    said = openings(script) + [
        screened(option[0]["text"]) for slot in script["slots"].values() for option in slot["say"]
    ]

    assert [text for text in said if concern_in(text, SIGNS) is not None] == []
