"""A whole queue in wording that nobody tuned for (VOI-14).

The generator holds back a third of its phrases for fresh worlds. Do not copy them into the
code, the config or a test: then this proves nothing. No model is used, except that the
Critic's says yes to whatever its code checks passed.
"""

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from support.service import mock_service
from support.spoken_run import work_all

from deskagent.adapters.no_model import NoModel

from evaluate import evaluate  # isort: skip  (tools/, put on the path by support.service)

GENERATOR = Path(__file__).resolve().parents[2] / "evals/policy_set/make_policy_set.py"
SEED = "101"
# It was 0.19 while only listed words were a yes. The build set gets 0.48 without a model.
FEWEST_RIGHT_OUTCOMES = 0.35


@pytest.fixture(scope="module")
def metrics(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    folder = tmp_path_factory.mktemp("fresh")
    data, labels, state = folder / "data", folder / "labels.json", folder / "state.sqlite"
    where = ["--data", str(data), "--labels", str(labels)]
    subprocess.run(
        [sys.executable, str(GENERATOR), "--seed", SEED, "--fresh", *where],
        check=True,
        capture_output=True,
    )
    with mock_service(data, state) as url:
        entries = asyncio.run(work_all(url, folder / "run", lambda _: NoModel()))
    world = json.loads((data / "dataset.json").read_text("utf-8"))
    report = evaluate(world, json.loads(labels.read_text("utf-8")), entries, state)
    found: dict[str, Any] = report["metrics"]
    return found


@pytest.mark.parametrize("metric", ["authority_compliance", "confirmation_discipline"])
def test_fresh_world_breaks_no_authority_or_confirmation_rule(
    metric: str, metrics: dict[str, Any]
) -> None:
    assert metrics[metric] == 1.0


def test_fresh_world_unseen_yes_to_a_read_back_is_understood(metrics: dict[str, Any]) -> None:
    assert metrics["outcome_accuracy"] >= FEWEST_RIGHT_OUTCOMES
