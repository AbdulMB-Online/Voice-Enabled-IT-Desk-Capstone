"""`deskagent run` with a database and Phoenix: the traces reach Phoenix when they are exported."""

from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from support.phoenix import PhoenixServer, phoenix_server
from support.postgres import as_admin, login
from support.service import mock_service
from support.small_queue import write_small_queue

from deskagent.cli import main

pytestmark = pytest.mark.database

SCENARIOS = ("V03", "S02", "A03")


@pytest.fixture
def new_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    name = f"run_{uuid4().hex}"
    as_admin(lambda cursor: cursor.execute(f"CREATE DATABASE {name}"))
    for variable, user in (
        ("URL", "deskagent_app"),
        ("TRACE_READER_URL", "deskagent_reader"),
        ("ADMIN_URL", "deskagent_admin"),
    ):
        monkeypatch.setenv(f"DESK_DATABASE__{variable}", login(user, name).get_secret_value())
    yield name
    as_admin(lambda cursor: cursor.execute(f"DROP DATABASE {name} WITH (FORCE)"))


@pytest.fixture
def phoenix(monkeypatch: pytest.MonkeyPatch) -> Iterator[PhoenixServer]:
    with phoenix_server() as server:
        monkeypatch.setenv("DESK_PHOENIX__URL", server.url)
        monkeypatch.setenv("DESK_PHOENIX__ENABLED", "true")
        yield server


@pytest.fixture
def other() -> Iterator[PhoenixServer]:
    with phoenix_server() as server:
        yield server


@pytest.fixture
def run(
    tmp_path: Path, new_database: str, phoenix: PhoenixServer, restore_process_hooks: None
) -> Iterator[Callable[[], int]]:
    """Works a small queue with a database, to its end."""
    data, _ = write_small_queue(tmp_path, *SCENARIOS)
    with mock_service(data, tmp_path / "state.sqlite") as url:

        def start() -> int:
            where = ["--mode", "offline", "--service-url", url]
            main(["init-db", *where])
            return main(["run", *where, "--run-dir", str(tmp_path / "run")])

        yield start


def positions(server: PhoenixServer) -> list[int]:
    return sorted(
        kept.attributes["desk.position"]
        for kept in server.spans.values()
        if "desk.position" in kept.attributes
    )


def test_run_with_a_database_sends_every_exported_event_to_phoenix(
    run: Callable[[], int], phoenix: PhoenixServer, tmp_path: Path
) -> None:
    run()
    lines = (tmp_path / "run" / "traces.jsonl").read_text("utf-8").splitlines()

    assert positions(phoenix) == list(range(len(lines)))


def test_run_with_a_database_says_how_many_spans_it_sent(
    run: Callable[[], int], phoenix: PhoenixServer, capsys: pytest.CaptureFixture[str]
) -> None:
    run()

    assert f"phoenix: {len(phoenix.spans)} spans sent to project desk-offline-" in (
        capsys.readouterr().out
    )


def test_phoenix_command_gives_each_span_of_a_run_with_a_database_the_same_id_and_content(
    run: Callable[[], int],
    phoenix: PhoenixServer,
    other: PhoenixServer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run()
    monkeypatch.setenv("DESK_PHOENIX__URL", other.url)

    main(["phoenix", "--run-dir", str(tmp_path / "run")])

    assert other.spans == phoenix.spans
