"""`deskagent run` with a database, from an empty one to the exported traces."""

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from support.postgres import as_admin, login
from support.service import mock_service
from support.small_queue import write_small_queue

from deskagent.cli import main
from deskagent.contracts import RequestTrace, TraceEvent

pytestmark = pytest.mark.database

SCENARIOS = ("V03", "S02", "A03")


@pytest.fixture
def new_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """One of its own, with nothing in it."""
    name = f"run_{uuid4().hex}"
    as_admin(lambda cursor: cursor.execute(f"CREATE DATABASE {name}"))
    monkeypatch.setenv("DESK_DATABASE__URL", login("deskagent_app", name).get_secret_value())
    monkeypatch.setenv(
        "DESK_DATABASE__TRACE_READER_URL", login("deskagent_reader", name).get_secret_value()
    )
    monkeypatch.setenv(
        "DESK_DATABASE__ADMIN_URL", login("deskagent_admin", name).get_secret_value()
    )
    yield name
    as_admin(lambda cursor: cursor.execute(f"DROP DATABASE {name} WITH (FORCE)"))


@pytest.fixture
def command(
    tmp_path: Path, new_database: str, restore_process_hooks: None
) -> Iterator[Callable[..., int]]:
    data, _ = write_small_queue(tmp_path, *SCENARIOS)
    with mock_service(data, tmp_path / "state.sqlite") as url:

        def start(name: str, *more: str) -> int:
            return main([name, "--mode", "offline", "--service-url", url, *more])

        yield start


def run(command: Callable[..., int], tmp_path: Path, *more: str) -> int:
    return command("run", "--run-dir", str(tmp_path / "run"), *more)


def rows(database: str, query: str) -> list[tuple[object, ...]]:
    return as_admin(lambda cursor: cursor.execute(query).fetchall(), database)


def exported(tmp_path: Path) -> list[TraceEvent]:
    lines = (tmp_path / "run" / "traces.jsonl").read_text("utf-8").splitlines()
    return [TraceEvent.model_validate_json(line) for line in lines]


def test_run_before_init_db_is_refused(
    command: Callable[..., int], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run(command, tmp_path)

    assert (code, "init-db" in capsys.readouterr().err) == (2, True)


def test_run_with_a_database_leaves_a_complete_history(
    command: Callable[..., int], tmp_path: Path
) -> None:
    command("init-db")
    run(command, tmp_path)

    held = json.loads((tmp_path / "run" / "history.json").read_text("utf-8"))
    assert (held["storage"], held["complete"], held["lost"]) == ("postgres", True, {})


def test_run_with_a_database_keeps_a_record_of_every_call(
    command: Callable[..., int], tmp_path: Path, new_database: str
) -> None:
    command("init-db")
    run(command, tmp_path)

    assert rows(new_database, "SELECT count(*) FROM call_record") == [(3,)]


def test_run_with_a_database_exports_every_trace(
    command: Callable[..., int], tmp_path: Path, new_database: str
) -> None:
    command("init-db")
    run(command, tmp_path)

    assert rows(new_database, "SELECT count(*) FROM trace.event") == [(len(exported(tmp_path)),)]


def test_run_recovered_adds_to_the_same_run(
    command: Callable[..., int], tmp_path: Path, new_database: str
) -> None:
    command("init-db")
    run(command, tmp_path)
    run(command, tmp_path, "--recover")

    assert rows(new_database, "SELECT count(*) FROM run") == [(1,)]


def test_run_with_a_database_traces_the_requests_it_sent(
    command: Callable[..., int], tmp_path: Path
) -> None:
    command("init-db")
    run(command, tmp_path)

    sent = [e.detail.operation for e in exported(tmp_path) if isinstance(e.detail, RequestTrace)]
    assert "post:handoffs" in sent


def test_run_with_a_database_keeps_nothing_private_in_it(
    command: Callable[..., int], tmp_path: Path, new_database: str
) -> None:
    command("init-db")
    run(command, tmp_path)

    kept = everything_in(new_database) + (tmp_path / "run" / "traces.jsonl").read_text("utf-8")
    assert [value for value in private_values(tmp_path) if value in kept] == []


def everything_in(database: str) -> str:
    tables = rows(
        database,
        "SELECT format('%I.%I', schemaname, tablename) FROM pg_tables"
        " WHERE schemaname IN ('public', 'trace')",
    )
    return "\n".join(
        str(row) for (table,) in tables for row in rows(database, f"SELECT t::text FROM {table} t")
    )


def private_values(tmp_path: Path) -> list[str]:
    """Who works here, what their tickets say, and what was said on the calls."""
    world = json.loads((tmp_path / "data" / "dataset.json").read_text("utf-8"))
    people = [e[key] for e in world["employees"].values() for key in ("name", "employee_number")]
    tickets = [ticket["summary"] for ticket in world["tickets"].values()]
    spoken = [line["text"] for s in world["scripts"].values() for line in s["opening"]]
    return people + tickets + spoken
