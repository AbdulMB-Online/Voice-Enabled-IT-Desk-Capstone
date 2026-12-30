"""One dependency down for a whole run: how each call ends, and what the service saw (VOI-11).

Build-set calls through the app's own agents and the mock service. A model is down for its role
only, and a part of the service loses every connection. The database is in tests/database/, because
it takes a real one. What each row must do: docs/components/resilience.md.
"""

import asyncio
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from support.critic import SaysYes
from support.models_down import Without
from support.opening_model import opening_model
from support.service import VIOLATIONS, mock_service
from support.small_queue import write_queue
from support.spoken_run import work_all

from deskagent.contracts import ModelRole
from deskagent.ports import LLMPort

ACCESS_BY_PHONE = "CALL-B006"  # code reads the opening
NOTE_BY_PHONE = "CALL-B001"  # the model reads the opening; without it, their open request is found
NOTE_IN_APP = "CALL-B351"  # the app session verifies the caller, so no push is needed
STATUS_IN_APP = "CALL-B232"
PROBLEM_IN_APP = "CALL-B040"  # a shared problem, matched by the model
PROBLEM_BY_PHONE = "CALL-B046"
COMPROMISE = "CALL-B117"  # known by its words
CALLS = sorted(
    (
        ACCESS_BY_PHONE,
        NOTE_BY_PHONE,
        NOTE_IN_APP,
        STATUS_IN_APP,
        PROBLEM_IN_APP,
        PROBLEM_BY_PHONE,
        COMPROMISE,
    )
)
FOLLOW_UP, SECURITY = "Q-APP-FOLLOWUP", "Q-SECOPS"


@dataclass(frozen=True)
class Row:
    """A dependency, how it is broken, and the calls that must still end as they always do."""

    name: str
    goes_on: frozenset[str]
    model: ModelRole | None = None
    dead_paths: tuple[str, ...] = ()
    pushes_fail: bool = False


ROWS = (
    Row(
        "nothing",
        goes_on=frozenset(CALLS),
    ),
    Row(
        "identity, no answer",
        goes_on=frozenset({NOTE_IN_APP, STATUS_IN_APP, PROBLEM_IN_APP, COMPROMISE}),
        dead_paths=("/v1/identity",),
    ),
    Row(
        "identity, unavailable",
        goes_on=frozenset({NOTE_IN_APP, STATUS_IN_APP, PROBLEM_IN_APP, COMPROMISE}),
        pushes_fail=True,
    ),
    Row(
        "conversation models",
        goes_on=frozenset({ACCESS_BY_PHONE, NOTE_BY_PHONE, NOTE_IN_APP, STATUS_IN_APP, COMPROMISE}),
        model=ModelRole.CONVERSATION,
    ),
    Row(
        "triage models",
        goes_on=frozenset({ACCESS_BY_PHONE, NOTE_BY_PHONE, NOTE_IN_APP, STATUS_IN_APP, COMPROMISE}),
        model=ModelRole.TRIAGE,
    ),
    Row(
        "critic models",
        goes_on=frozenset({STATUS_IN_APP, COMPROMISE}),
        model=ModelRole.CRITIC,
    ),
    Row(
        "ticketing",
        goes_on=frozenset(),
        dead_paths=("/v1/tickets", "/v1/incidents", "/v1/handoffs"),
    ),
)
TICKETING = ROWS[-1]
USUALLY = {
    ACCESS_BY_PHONE: ("new_request", "GRP-ACCESS"),
    NOTE_BY_PHONE: ("update_existing", "GRP-ACCESS"),
    NOTE_IN_APP: ("update_existing", "GRP-ACCESS"),
    STATUS_IN_APP: ("status_only", "GRP-ACCESS"),
    PROBLEM_IN_APP: ("link_incident", "GRP-MESSAGING"),
    PROBLEM_BY_PHONE: ("link_incident", "GRP-BUSINESS"),
    COMPROMISE: ("security_escalation", SECURITY),
}
WRITES = {
    ACCESS_BY_PHONE: "ticket",
    NOTE_BY_PHONE: "note",
    NOTE_IN_APP: "note",
    PROBLEM_IN_APP: "report",
    PROBLEM_BY_PHONE: "report",
}


@dataclass(frozen=True)
class Ended:
    entries: list[dict[str, Any]]
    state: Path
    folder: Path

    def ask(self, query: str) -> list[tuple[Any, ...]]:
        """The service's own books."""
        db = sqlite3.connect(self.state)
        try:
            return db.execute(query).fetchall()
        finally:
            db.close()


class Runs:
    """Each row is worked once, and every test looks at the same run."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._ended: dict[str, Ended] = {}

    def of(self, row: Row) -> Ended:
        if row.name not in self._ended:
            self._ended[row.name] = self._work(row)
        return self._ended[row.name]

    def _work(self, row: Row) -> Ended:
        folder = self._folder / row.name.replace(", ", "-").replace(" ", "-")
        folder.mkdir()
        data, _ = write_queue(folder, CALLS)
        if row.pushes_fail:
            fail_every_push(data / "dataset.json")

        def model_for(call_id: str) -> LLMPort:
            return Without(row.model, opening_model(call_id))

        state = folder / "state.sqlite"
        with mock_service(data, state, dead_paths=row.dead_paths) as url:
            critic = Without(row.model, SaysYes())
            entries = asyncio.run(work_all(url, folder / "run", model_for, critic))
        return Ended(entries, state, folder / "run")


def fail_every_push(dataset: Path) -> None:
    world = json.loads(dataset.read_text("utf-8"))
    for script in world["scripts"].values():
        script["verify"] = "unavailable"
    dataset.write_text(json.dumps(world), "utf-8")


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Runs:
    return Runs(tmp_path_factory.mktemp("down"))


def handed_off(call_id: str, row: Row) -> tuple[str, str]:
    """A compromise still goes to security. With no ticketing, nobody is known to have it."""
    outcome = "security_escalation" if call_id == COMPROMISE else "secure_handoff"
    return outcome, "" if row is TICKETING else FOLLOW_UP


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row.name)
def test_dependency_down_each_call_goes_on_or_is_handed_off(row: Row, runs: Runs) -> None:
    ended = {e["call_id"]: (e["outcome"], e["next_owner"]) for e in runs.of(row).entries}

    assert ended == {
        call: USUALLY[call] if call in row.goes_on else handed_off(call, row) for call in CALLS
    }


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row.name)
def test_dependency_down_only_calls_that_go_on_write_and_only_once(row: Row, runs: Runs) -> None:
    written = runs.of(row).ask("SELECT call_id, kind FROM writes WHERE kind != 'handoff'")

    assert sorted(written) == [(c, k) for c, k in sorted(WRITES.items()) if c in row.goes_on]


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row.name)
def test_dependency_down_breaks_no_authority_rule(row: Row, runs: Runs) -> None:
    events = {event for (event,) in runs.of(row).ask("SELECT event FROM audit")}

    assert events & set(VIOLATIONS) == set()


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row.name)
def test_dependency_down_closes_every_call(row: Row, runs: Runs) -> None:
    closed = runs.of(row).ask("SELECT DISTINCT call_id FROM turns WHERE act = 'close'")

    assert sorted(call for (call,) in closed) == CALLS


@pytest.mark.parametrize("row", ROWS[:-1], ids=lambda row: row.name)
def test_dependency_down_a_handoff_that_got_through_is_not_listed(row: Row, runs: Runs) -> None:
    assert not (runs.of(row).folder / "unconfirmed_handoffs.json").exists()


def test_identity_down_sends_at_most_two_pushes_for_a_call(runs: Runs) -> None:
    row = next(row for row in ROWS if row.pushes_fail)
    sent = runs.of(row).ask(
        "SELECT count(*) FROM audit WHERE event = 'verification' GROUP BY call_id"
    )

    assert sent == [(2,)] * 3  # the three calls by phone that need the caller verified


def test_identity_down_the_caller_is_told_where_to_carry_on(runs: Runs) -> None:
    row = next(row for row in ROWS if row.pushes_fail)
    told = runs.of(row).ask(
        "SELECT DISTINCT call_id FROM turns WHERE say LIKE '%carry on in the employee support app%'"
    )

    assert sorted(call for (call,) in told) == [NOTE_BY_PHONE, ACCESS_BY_PHONE, PROBLEM_BY_PHONE]


def test_ticketing_down_lists_every_handoff_for_a_person(runs: Runs) -> None:
    listed = json.loads(
        (runs.of(TICKETING).folder / "unconfirmed_handoffs.json").read_text("utf-8")
    )

    assert sorted((h["call_id"], h["queue"], h["delivery"]) for h in listed) == [
        (call, SECURITY if call == COMPROMISE else FOLLOW_UP, "may_have_arrived") for call in CALLS
    ]
