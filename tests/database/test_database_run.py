"""`deskagent run` with a database, from an empty one to the exported traces."""

import json
from collections.abc import Callable, Iterator, Sequence
from functools import partial
from pathlib import Path
from uuid import uuid4

import pytest
from support.postgres import Outages, as_admin, login
from support.service import mock_service
from support.small_queue import write_small_queue

from deskagent import bootstrap
from deskagent.adapters.files import RunFolder
from deskagent.adapters.postgres import OpenStores
from deskagent.cli import main
from deskagent.contracts import RequestTrace, SubmissionEntry, TraceEvent
from deskagent.ports import StoreUnavailable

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


def files_in(folder: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


def test_run_recovered_after_its_records_were_deleted_is_refused_and_left_as_it_was(
    command: Callable[..., int], tmp_path: Path, new_database: str
) -> None:
    """Going on would replace its traces with the few from the recovery."""
    command("init-db")
    run(command, tmp_path)
    before = files_in(tmp_path / "run")
    as_admin(lambda cursor: cursor.execute("DELETE FROM run"), new_database)

    code = run(command, tmp_path, "--recover")

    assert (code, files_in(tmp_path / "run")) == (2, before)


def test_run_recovered_without_its_database_keeps_the_traces_it_had(
    command: Callable[..., int], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    command("init-db")
    run(command, tmp_path)
    before = exported(tmp_path)
    monkeypatch.delenv("DESK_DATABASE__URL")
    monkeypatch.delenv("DESK_DATABASE__TRACE_READER_URL")

    run(command, tmp_path, "--recover")

    assert exported(tmp_path)[: len(before)] == before


def test_run_with_a_database_traces_the_requests_it_sent(
    command: Callable[..., int], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no recorded answers every call is handed off, whatever is recorded later."""
    monkeypatch.setenv("DESK_MODELS__RECORDINGS_FOLDER", str(tmp_path / "no_recordings"))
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


# An outage during the run (VOI-11)


@pytest.fixture
def outages(monkeypatch: pytest.MonkeyPatch) -> Outages:
    between = Outages()
    monkeypatch.setattr(
        bootstrap, "open_stores", partial(bootstrap.open_stores, between=between.between)
    )
    return between


def go_down_with_the_first_call(outages: Outages, monkeypatch: pytest.MonkeyPatch) -> None:
    make_runner = bootstrap.make_runner

    async def then_down(*of_the_run: object) -> object:
        runner = await make_runner(*of_the_run)  # type: ignore[arg-type]
        outages.down = True
        return runner

    monkeypatch.setattr(bootstrap, "make_runner", then_down)


def come_back_after_the_last_call(outages: Outages, monkeypatch: pytest.MonkeyPatch) -> None:
    write_submission = RunFolder.write_submission

    def then_up(kept: RunFolder, entries: Sequence[SubmissionEntry]) -> Path:
        outages.down = False
        return write_submission(kept, entries)

    monkeypatch.setattr(RunFolder, "write_submission", then_up)


def history(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "run" / "history.json").read_text("utf-8"))


def missed(tmp_path: Path) -> Path:
    return tmp_path / "run" / "missed_history.jsonl"


def test_run_through_an_outage_that_ends_adds_what_was_missed(
    command: Callable[..., int],
    tmp_path: Path,
    outages: Outages,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command("init-db")
    go_down_with_the_first_call(outages, monkeypatch)
    come_back_after_the_last_call(outages, monkeypatch)
    run(command, tmp_path)

    assert (history(tmp_path)["complete"], missed(tmp_path).exists()) == (True, False)


def test_run_exports_what_was_missed_in_the_order_it_happened(
    command: Callable[..., int],
    tmp_path: Path,
    outages: Outages,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command("init-db")
    go_down_with_the_first_call(outages, monkeypatch)
    come_back_after_the_last_call(outages, monkeypatch)
    run(command, tmp_path)

    times = [event.at for event in exported(tmp_path)]
    assert times == sorted(times)


def test_run_that_ends_during_an_outage_keeps_what_was_missed(
    command: Callable[..., int],
    tmp_path: Path,
    outages: Outages,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command("init-db")
    go_down_with_the_first_call(outages, monkeypatch)
    run(command, tmp_path)

    held = history(tmp_path)
    assert (held["complete"], held["lost"], missed(tmp_path).exists()) == (False, {}, True)


def test_run_recovered_after_the_outage_has_a_complete_history(
    command: Callable[..., int],
    tmp_path: Path,
    outages: Outages,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command("init-db")
    with monkeypatch.context() as during:
        go_down_with_the_first_call(outages, during)
        run(command, tmp_path)
    outages.down = False

    run(command, tmp_path, "--recover")

    assert (history(tmp_path)["complete"], missed(tmp_path).exists()) == (True, False)


def test_run_recovered_while_its_missed_history_cannot_be_added_is_left_as_it_was(
    command: Callable[..., int],
    tmp_path: Path,
    outages: Outages,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command("init-db")
    with monkeypatch.context() as during:
        go_down_with_the_first_call(outages, during)
        run(command, tmp_path)
    outages.down = False
    before = files_in(tmp_path / "run")

    async def down_again(_: OpenStores) -> int:
        raise StoreUnavailable

    monkeypatch.setattr(OpenStores, "add_missed", down_again)
    code = run(command, tmp_path, "--recover")

    assert (code, files_in(tmp_path / "run")) == (2, before)
