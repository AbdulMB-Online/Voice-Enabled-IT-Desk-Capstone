"""Whole self-help calls, spoken to by the mock service's own callers (VOI-23).

Real recorded answers read the openings. The build set's answer key stands in for the model that
sorts symptoms, and nothing else has a model, so each step's result is read by the rules alone.
"""

import asyncio
import json
from typing import Any

import pytest
from support.incident_facts import CALLER_SAID, AnswerKey
from support.models import recorded_answers
from support.service import mock_service
from support.small_queue import write_queue
from support.spoken_run import work_all
from support.triage_facts import DATASET, LABELS

from deskagent.agents.caller_reading import ReadCaller
from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.domain.triage.symptom import SymptomPair, SymptomQuestion
from deskagent.ports import LLMPort, ModelUnavailable
from deskagent.ports.llm import ReplyT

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
