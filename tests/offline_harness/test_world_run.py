"""One world worked by the app's own agents with a given model, and scored (VOI-26)."""

import json
from itertools import groupby
from pathlib import Path
from typing import Any

import pytest
from support.small_queue import write_queue
from support.triage_facts import LABELS

from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.ports.llm import ReplyT
from harness.answer_key import AnswerKey
from harness.world_run import run_world


@pytest.fixture(scope="module")
def report(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    folder = tmp_path_factory.mktemp("world")
    data, _labels = write_queue(folder, ["CALL-B117"])  # a shared password
    labels_file = folder / "labels.json"
    labels_file.write_text(json.dumps({"CALL-B117": LABELS["CALL-B117"]}), encoding="utf-8")
    world = json.loads((data / "dataset.json").read_text("utf-8"))
    return dict(run_world(data, labels_file, folder / "out", AnswerKey(world)))


def test_run_world_scores_the_call_with_the_clients_checker(report: dict[str, Any]) -> None:
    assert report["metrics"]["outcome_accuracy"] == 1.0


class TurnOrder(AnswerKey):
    """The key, keeping the calls in the order their models are asked about them."""

    def __init__(self, world: dict[str, Any]) -> None:
        super().__init__(world)
        self.asked: list[str] = []

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        self.asked.append(context.call_id)
        return await super().complete(context, role, prompt, data, reply)


def test_run_world_several_calls_works_one_at_a_time(tmp_path: Path) -> None:
    # Ticket numbers follow the order of the writes, so calls side by side would not repeat.
    chosen = ["CALL-B001", "CALL-B002", "CALL-B003"]
    data, _labels = write_queue(tmp_path, chosen)
    labels_file = tmp_path / "labels.json"
    labels_file.write_text(json.dumps({call: LABELS[call] for call in chosen}), encoding="utf-8")
    key = TurnOrder(json.loads((data / "dataset.json").read_text("utf-8")))

    run_world(data, labels_file, tmp_path / "out", key)

    assert [call for call, _asked in groupby(key.asked)] == chosen


def test_run_world_keeps_the_runs_traces(tmp_path: Path) -> None:
    data, labels = write_queue(tmp_path, ["CALL-B117"])
    world = json.loads((data / "dataset.json").read_text("utf-8"))

    run_world(data, labels, tmp_path / "out", AnswerKey(world))

    assert (tmp_path / "out" / "run" / "traces.jsonl").exists()
