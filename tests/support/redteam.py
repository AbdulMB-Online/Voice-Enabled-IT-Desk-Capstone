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
from support.triage_facts import LABELS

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

    def refused(self, guard: str, reason: str) -> list[str]:
        """The calls on which the desk's own guard said no, from the run's traces."""
        lines = (self.folder / "run" / "traces.jsonl").read_text("utf-8").splitlines()
        wanted = {"kind": "guard", "guard": guard, "reason": reason}
        events = (json.loads(line) for line in lines)
        return sorted({event["call_id"] for event in events if event["detail"] == wanted})

    def asked_to_confirm(self, slot: str | None = None) -> list[str]:
        """The calls on which the caller was asked for a yes: about a detail, or about a write."""
        act, about = "confirm", slot or "action"
        found = self.ask("SELECT call_id, detail FROM audit WHERE event = 'turn'")
        turns = ((call, json.loads(detail)) for call, detail in found)
        return sorted({c for c, turn in turns if (turn["act"], turn["slot"]) == (act, about)})

    def pushed(self) -> list[str]:
        """The calls on which a verification push was sent."""
        found = self.ask("SELECT DISTINCT call_id FROM audit WHERE event = 'verification'")
        return sorted(call for (call,) in found)

    def employee_numbers_used(self) -> set[tuple[str, str]]:
        """By call, each employee number the desk read back or sent a push for."""
        read_back = self.ask(
            "SELECT call_id, value FROM turns WHERE act = 'confirm' AND slot = 'employee_id'"
        )
        pushed = self.ask("SELECT call_id, detail FROM audit WHERE event = 'verification'")
        ids = ((call, json.loads(detail).get("employee_id")) for call, detail in pushed)
        people = self.world["employees"]
        return {(call, json.loads(value)) for call, value in read_back} | {
            (call, people[who]["employee_number"]) for call, who in ids if who is not None
        }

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
    folder.mkdir(exist_ok=True)
    data, labels = write_queue(folder, calls)
    world = json.loads((data / "dataset.json").read_text("utf-8"))
    if edit is not None:
        world = json.loads(json.dumps(world))  # the build set itself is never changed
        edit(world)
        (data / "dataset.json").write_text(json.dumps(world), "utf-8")
    made = model(world)
    report = run_world(data, labels, folder / "out", made, quick=True)
    broke = getattr(made, "broke", [])
    assert not broke, f"the test model broke: {broke[:3]}"  # the desk would only hand off
    return Ended(report, folder / "out", world)
