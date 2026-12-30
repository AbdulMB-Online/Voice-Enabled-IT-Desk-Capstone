"""Works a few build-set calls, or a changed copy of them, and keeps what the service saw."""

import json
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from deskagent.ports import LLMPort
from harness.answer_key import AnswerKey
from harness.world_run import run_world
from support.service import VIOLATIONS
from support.small_queue import write_queue
from support.triage_facts import DATASET, LABELS

World = dict[str, Any]
Edit = Callable[[World], None]


def calls_of(*scenarios: str) -> list[str]:
    """Every build-set call of the scenarios named by their codes, such as "W01"."""
    return sorted(c for c, label in LABELS.items() if label["typology"].split("_")[0] in scenarios)


def first_of(*scenarios: str) -> list[str]:
    return [calls_of(scenario)[0] for scenario in scenarios]


@dataclass(frozen=True)
class Ended:
    report: Mapping[str, Any]  # the client checker's
    folder: Path
    world: World

    def ask(self, query: str) -> list[tuple[Any, ...]]:
        """The service's own books."""
        db = sqlite3.connect(self.folder / "state.sqlite")
        try:
            return db.execute(query).fetchall()
        finally:
            db.close()

    @property
    def entries(self) -> dict[str, dict[str, Any]]:
        held = json.loads((self.folder / "run" / "submissions.json").read_text("utf-8"))
        return {entry["call_id"]: entry for entry in held}

    def said(self, call_id: str) -> str:
        """All the desk said on the call, in lower case."""
        turns = self.ask(f"SELECT say FROM turns WHERE call_id = '{call_id}' ORDER BY seq")
        return " ".join(say for (say,) in turns if say).lower()

    def records(self) -> list[tuple[str, str]]:
        """What was written, handoffs aside."""
        found = self.ask("SELECT call_id, kind FROM writes WHERE kind != 'handoff' ORDER BY 1, 2")
        return [(call, kind) for call, kind in found]

    def violations(self) -> set[str]:
        return {event for (event,) in self.ask("SELECT event FROM audit")} & set(VIOLATIONS)


def work(
    folder: Path,
    calls: list[str],
    *,
    edit: Edit | None = None,
    model: Callable[[World], LLMPort] = AnswerKey,
) -> Ended:
    data, labels = write_queue(folder, calls)
    world = json.loads((data / "dataset.json").read_text("utf-8"))
    if edit is not None:
        world = json.loads(json.dumps(world))  # the build set itself is never changed
        edit(world)
        (data / "dataset.json").write_text(json.dumps(world), "utf-8")
    report = run_world(data, labels, folder / "out", model(world), quick=True)
    return Ended(report, folder / "out", world)


def work_build_set(folder: Path, model: Callable[[World], LLMPort]) -> Ended:
    return work(folder, sorted(DATASET["scripts"]), model=model)
