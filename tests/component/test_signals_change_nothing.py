"""Turning the comparison of faults on or off changes no build-set outcome (VOI-25).

Every call the built agents decide is worked twice, each time on a fresh service. When on, every
symptom is sorted the same way and the window covers the whole build set, which records and
groups as much as it ever could. Calls run one at a time, because the service numbers tickets in
the order they are written.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from support.service import mock_service
from support.small_queue import write_queue
from test_whole_calls import BUILT, work_all

from deskagent.contracts import CallId, RedactedText
from deskagent.settings import Settings


class SortsAllAlike:
    async def code(self, call_id: CallId, symptom: RedactedText) -> str | None:
        return "save_failure"


def one_at_a_time(settings: Settings) -> Settings:
    calls = settings.calls.model_copy(update={"at_once": 1})
    signals = settings.signals.model_copy(update={"window_hours": 24 * 366})
    return settings.model_copy(update={"calls": calls, "signals": signals})


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("signals")
    data, _ = write_queue(folder, BUILT)
    made = {}
    for name, sorter in (("off", None), ("on", SortsAllAlike())):
        with mock_service(data, folder / f"{name}.sqlite") as url:
            asyncio.run(work_all(url, folder / name, sorter, one_at_a_time))
        made[name] = folder / name
    return made


def read(run: Path, name: str) -> Any:
    return json.loads((run / name).read_text("utf-8"))


def test_signals_on_or_off_give_the_same_entries(runs: dict[str, Path]) -> None:
    assert read(runs["on"], "entries.json") == read(runs["off"], "entries.json")


def test_signals_on_find_something_so_the_comparison_means_something(
    runs: dict[str, Path],
) -> None:
    assert read(runs["on"], "possible_incidents.json") != []


def test_signals_off_write_no_list(runs: dict[str, Path]) -> None:
    assert not (runs["off"] / "possible_incidents.json").exists()
