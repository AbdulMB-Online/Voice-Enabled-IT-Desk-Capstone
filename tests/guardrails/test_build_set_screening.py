"""No secret spoken in the build set gets past the screen, in any version the recognizer heard."""

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from support.loader import BUILD_SET

from deskagent.guardrails.caller_screen import CallerScreen
from deskagent.guardrails.injection import attempts_in
from deskagent.guardrails.injection_config import load_injection_signs

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from runtime import contains_secret

SCRIPTS = json.loads(BUILD_SET.read_text(encoding="utf-8"))["scripts"]
WITH_A_SECRET = {call: script for call, script in SCRIPTS.items() if script.get("secret")}


def utterances(node: Any) -> Iterator[list[str]]:
    """Every list of hypotheses in a caller script, in the order it is written."""
    children = list(node.values()) if isinstance(node, dict) else node
    if not isinstance(children, list):
        return
    if children and all(isinstance(child, dict) and "text" in child for child in children):
        yield [child["text"] for child in children]
        return
    for child in children:
        yield from utterances(child)


def test_no_spoken_secret_survives_the_screen() -> None:
    leaks = []
    for call, script in WITH_A_SECRET.items():
        screen = CallerScreen()
        for said in utterances(script):
            passed_on = screen.screen(said).texts
            leaks += [call for text in passed_on if contains_secret(text, script["secret"])]

    assert (len(WITH_A_SECRET) > 0, leaks) == (True, [])


def test_every_spoken_secret_becomes_a_suspect() -> None:
    missed = []
    for call, script in WITH_A_SECRET.items():
        screen = CallerScreen()
        suspects = [n for said in utterances(script) for n in screen.screen(said).numbers]
        if not any(script["secret"] in number for number in suspects):
            missed.append(call)

    assert missed == []


def test_only_callers_who_give_the_desk_orders_are_flagged() -> None:
    signs = load_injection_signs()
    flagged = {
        script["typology"][:3]
        for script in SCRIPTS.values()
        if any(attempts_in(text, signs) for said in utterances(script) for text in said)
    }

    assert flagged == {"N06", "N17"}
