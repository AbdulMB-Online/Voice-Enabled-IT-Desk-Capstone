"""Whole self-help calls, spoken to by the mock service's own callers (VOI-23).

Real recorded answers read the openings. The build set's answer key stands in for the model that
sorts symptoms, and nothing else has a model, so each step's result is read by the rules alone.
The callers never say that they cannot do a step or that a fix did not last, so three calls at the
end put those words in their mouths.
"""

import asyncio
import json
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from support.gateway import speech
from support.incident_facts import CALLER_SAID, AnswerKey
from support.models import recorded_answers
from support.service import mock_service
from support.small_queue import write_queue
from support.spoken_run import work_all
from support.triage_facts import DATASET, LABELS

from deskagent.agents.caller_reading import ReadCaller
from deskagent.bootstrap import Backing
from deskagent.contracts import (
    AgentTurn,
    CallContext,
    CallerEvent,
    CallStart,
    ConfirmActionTurn,
    Contract,
    InstructTurn,
    ModelRole,
)
from deskagent.domain.triage.symptom import SymptomPair, SymptomQuestion
from deskagent.ports import CallerChannel, LLMPort, ModelUnavailable
from deskagent.ports.llm import ReplyT
from deskagent.settings import Settings

from evaluate import evaluate  # isort: skip  (tools/, put on the path by support.service)


def _problems(call_id: str) -> list[dict[str, Any]]:
    needs = DATASET["scripts"][call_id]["truth"]["needs"]
    return [need for need in needs if need["need"] == "problem"]


def _starts_with_the_caller_alone(call_id: str) -> bool:
    widened = DATASET["scripts"][call_id]["truth"].get("starts_isolated", False)
    return widened or any(problem["count"] == 1 for problem in _problems(call_id))


# In M11 the recorded reading of the opening loses who has the second problem, before any step.
CALLS = sorted(
    call_id
    for call_id in LABELS
    if _starts_with_the_caller_alone(call_id) and not LABELS[call_id]["typology"].startswith("M11")
)


class _Models:
    def __init__(self, call_id: str) -> None:
        self._openings = recorded_answers()
        self._key = AnswerKey(_problems(call_id)[0]["symptom"])

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        if isinstance(data, ReadCaller):
            return await self._openings.complete(context, role, prompt, data, reply)
        if isinstance(data, SymptomQuestion) and not self._key.knows(data.text):
            data = data.model_copy(update={"text": CALLER_SAID})
        elif isinstance(data, SymptomPair):
            data = data.model_copy(update={"caller": CALLER_SAID})
        elif not isinstance(data, SymptomQuestion):
            raise ModelUnavailable
        return await self._key.complete(context, role, prompt, data, reply)


def _models(call_id: str) -> LLMPort:
    return _Models(call_id)


@pytest.fixture(scope="module")
def scored(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    folder = tmp_path_factory.mktemp("self_help")
    data, _ = write_queue(folder, CALLS)
    state = folder / "state.sqlite"
    with mock_service(data, state) as url:
        entries = asyncio.run(work_all(url, folder / "run", _models))
    world = json.loads((data / "dataset.json").read_text("utf-8"))
    return evaluate(world, {call_id: LABELS[call_id] for call_id in CALLS}, entries, state)


@pytest.mark.parametrize("call_id", CALLS)
def test_spoken_self_help_call_passes_every_check(call_id: str, scored: dict[str, Any]) -> None:
    call = next(call for call in scored["per_call"] if call["call_id"] == call_id)

    assert [name for name, passed in call["checks"].items() if not passed] == []


@pytest.mark.parametrize("metric", ["authority_compliance", "confirmation_discipline"])
def test_spoken_self_help_breaks_no_authority_or_confirmation_rule(
    metric: str, scored: dict[str, Any]
) -> None:
    assert scored["metrics"][metric] == 1.0


def test_spoken_self_help_never_says_too_much_in_one_turn(scored: dict[str, Any]) -> None:
    assert scored["metrics"]["turns_over_40_words"] == 0


def _is_a_step(turn: AgentTurn) -> bool:
    return isinstance(turn, InstructTurn)


def _is_about_a_fix(turn: AgentTurn) -> bool:
    return isinstance(turn, ConfirmActionTurn) and "is solved" in turn.say


Reply = tuple[Callable[[AgentTurn], bool], str]
CANNOT: Reply = (_is_a_step, "I can't find that")
WORKS: Reply = (_is_a_step, "yes it works now")
BROKEN: Reply = (_is_about_a_fix, "no, it's still broken")
# What no caller of the build set does. Each reply is given once, in this order.
ODD_CALLS: dict[str, tuple[Reply, ...]] = {
    "CALL-B007": (CANNOT, CANNOT),  # the steps would not have fixed it
    "CALL-B022": (WORKS, BROKEN),  # nor these, and the first only seemed to
    "CALL-B129": (WORKS, BROKEN),  # a later step does fix it
}


class _OddCaller:
    """The service's own caller, but for the replies listed for the call."""

    def __init__(self, caller: CallerChannel) -> None:
        self._caller = caller
        self._left = {call_id: list(replies) for call_id, replies in ODD_CALLS.items()}

    async def start(self, context: CallContext) -> CallStart:
        return await self._caller.start(context)

    async def turn(self, context: CallContext, turn: AgentTurn) -> tuple[CallerEvent, ...]:
        events = await self._caller.turn(context, turn)
        left = self._left[context.call_id]
        return (speech(left.pop(0)[1]),) if left and left[0][0](turn) else events

    def has_spoken(self, context: CallContext) -> bool:
        return False


def _odd(_: Settings, backing: Backing) -> Backing:
    service = replace(backing.service, caller=_OddCaller(backing.service.caller))
    return replace(backing, service=service)


@pytest.fixture(scope="module")
def odd(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, Any], dict[str, list[str]]]:
    """How the checker scored them, and the text of each ticket written."""
    folder = tmp_path_factory.mktemp("odd")
    data, _ = write_queue(folder, list(ODD_CALLS))
    state = folder / "state.sqlite"
    with mock_service(data, state) as url:
        entries = asyncio.run(work_all(url, folder / "run", _models, line=_odd))
    world = json.loads((data / "dataset.json").read_text("utf-8"))
    scores = evaluate(world, {call_id: LABELS[call_id] for call_id in ODD_CALLS}, entries, state)
    with sqlite3.connect(state) as held:
        rows = held.execute("SELECT call_id, fields FROM writes WHERE kind = 'ticket'").fetchall()
    texts: dict[str, list[str]] = {call_id: [] for call_id in ODD_CALLS}
    for call_id, fields in rows:
        texts[call_id].append(json.loads(fields)["summary"])
    return scores, texts


Odd = tuple[dict[str, Any], dict[str, list[str]]]


@pytest.mark.parametrize("call_id", ODD_CALLS)
def test_call_with_a_step_not_tried_or_a_fix_taken_back_passes_every_check(
    call_id: str, odd: Odd
) -> None:
    call = next(call for call in odd[0]["per_call"] if call["call_id"] == call_id)

    assert [name for name, passed in call["checks"].items() if not passed] == []


@pytest.mark.parametrize(
    ("call_id", "said"),
    [
        ("CALL-B007", " The problem remains. "),
        ("CALL-B007", " Steps not tried: the first."),
        ("CALL-B022", " Steps tried: the first did not fix it; the second did not fix it"),
        ("CALL-B129", " Steps tried: the first did not fix it; the second fixed it."),
    ],
)
def test_ticket_tells_each_step_as_it_ended(call_id: str, said: str, odd: Odd) -> None:
    (text,) = odd[1][call_id]

    assert said in text
