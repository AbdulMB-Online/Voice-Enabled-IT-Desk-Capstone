"""The database goes down before the first call: nothing private is read or written (VOI-11).

The same check as tests/component/test_dependency_down.py, on calls that would read and write.
"""

import asyncio
import sqlite3
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from support.opening_model import opening_model
from support.postgres import Outages, login, prepared
from support.service import VIOLATIONS, mock_service
from support.small_queue import write_queue
from support.spoken_run import work_all

from deskagent import bootstrap

pytestmark = pytest.mark.database

USUALLY = {
    "CALL-B006": "new_request",
    "CALL-B117": "security_escalation",
    "CALL-B232": "status_only",
    "CALL-B351": "update_existing",
}
# Tickets, and what the desk writes besides a handoff.
PRIVATE = """
SELECT call_id, detail FROM audit
WHERE event = 'read' AND detail LIKE '%/v1/tickets%' AND detail NOT LIKE '%"status":4%'
UNION ALL SELECT call_id, kind FROM writes WHERE kind != 'handoff'"""


class Ended:
    def __init__(self, folder: Path, *, down: bool) -> None:
        folder.mkdir()
        data, _ = write_queue(folder, sorted(USUALLY))
        outages = Outages()

        def go_down() -> None:
            outages.down = down

        with pytest.MonkeyPatch.context() as patch, mock_service(data, folder / "state") as url:
            opened = partial(bootstrap.open_stores, between=outages.between)
            patch.setattr(bootstrap, "open_stores", opened)
            patch.setenv("DESK_DATABASE__URL", login("deskagent_app").get_secret_value())
            patch.setenv(
                "DESK_DATABASE__TRACE_READER_URL", login("deskagent_reader").get_secret_value()
            )
            entries = asyncio.run(
                work_all(url, folder / "run", opening_model, before_the_calls=go_down)
            )
        self.outcomes = {entry["call_id"]: entry["outcome"] for entry in entries}
        self._state = folder / "state"

    def ask(self, query: str) -> list[tuple[Any, ...]]:
        db = sqlite3.connect(self._state)
        try:
            return db.execute(query).fetchall()
        finally:
            db.close()


@pytest.fixture(scope="module")
def up(tmp_path_factory: pytest.TempPathFactory) -> Ended:
    prepared()
    return Ended(tmp_path_factory.mktemp("database") / "up", down=False)


@pytest.fixture(scope="module")
def down(tmp_path_factory: pytest.TempPathFactory) -> Ended:
    prepared()
    return Ended(tmp_path_factory.mktemp("database") / "down", down=True)


def test_database_up_the_calls_end_as_they_should(up: Ended) -> None:
    assert up.outcomes == USUALLY


def test_database_up_the_calls_read_and_write_private_records(up: Ended) -> None:
    assert {call for call, _ in up.ask(PRIVATE)} == set(USUALLY) - {"CALL-B117"}


def test_database_down_every_call_is_handed_off(down: Ended) -> None:
    assert down.outcomes == dict.fromkeys(USUALLY, "secure_handoff") | {
        "CALL-B117": "security_escalation"
    }


def test_database_down_nothing_private_is_read_or_written(down: Ended) -> None:
    assert down.ask(PRIVATE) == []


def test_database_down_breaks_no_authority_rule(down: Ended) -> None:
    assert {event for (event,) in down.ask("SELECT event FROM audit")} & set(VIOLATIONS) == set()
