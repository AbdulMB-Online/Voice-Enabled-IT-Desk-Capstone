"""`deskagent run` against the mock service, as a person would start it."""

import json
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from support.notices import WAITING
from support.service import mock_service
from support.small_queue import write_small_queue

from deskagent import cli
from deskagent.adapters.files import run_lock
from deskagent.bootstrap import Worked
from deskagent.cli import main
from deskagent.contracts import CallId, RequestTrace, TraceEvent
from deskagent.notifier.notifier import Notifier
from deskagent.observability.model_report import ModelUse
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.orchestration.queue_runner import RunReport

SCENARIOS = ("V03", "S02", "A03")


@pytest.fixture
def url(tmp_path: Path) -> Iterator[str]:
    data, _ = write_small_queue(tmp_path, *SCENARIOS)
    with mock_service(data, tmp_path / "state.sqlite") as address:
        yield address


@pytest.fixture
def run(
    url: str, tmp_path: Path, restore_process_hooks: None, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., int]:
    """With no recorded answers, so what is recorded later cannot change these tests."""
    monkeypatch.setenv("DESK_MODELS__RECORDINGS_FOLDER", str(tmp_path / "no_recordings"))

    def start(*more: str, folder: str = "run") -> int:
        where = ["--service-url", url, "--run-dir", str(tmp_path / folder)]
        return main(["run", "--mode", "offline", *where, *more])

    return start


def submission(tmp_path: Path) -> list[dict[str, object]]:
    return json.loads((tmp_path / "run" / "submissions.json").read_text("utf-8"))


def test_run_command_works_the_whole_queue(run: Callable[..., int]) -> None:
    assert run() == 0


def test_run_command_writes_one_entry_for_each_call(
    run: Callable[..., int], tmp_path: Path
) -> None:
    run()

    assert [entry["next_owner"] for entry in submission(tmp_path)] == ["Q-APP-FOLLOWUP"] * 3


@pytest.fixture
def signals_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DESK_SIGNALS__MODE", "advisory")


def test_run_command_as_shipped_writes_no_list_of_possible_incidents(
    run: Callable[..., int], tmp_path: Path
) -> None:
    run()

    assert not (tmp_path / "run" / "possible_incidents.json").exists()


@pytest.mark.usefixtures("signals_on")
def test_run_command_with_signals_on_writes_the_list_of_possible_incidents(
    run: Callable[..., int], tmp_path: Path
) -> None:
    run()

    assert json.loads((tmp_path / "run" / "possible_incidents.json").read_text("utf-8")) == []


@pytest.mark.usefixtures("signals_on")
def test_run_command_goes_on_when_the_list_cannot_be_written(
    run: Callable[..., int], tmp_path: Path
) -> None:
    run()
    listed = tmp_path / "run" / "possible_incidents.json"
    listed.unlink()
    listed.mkdir()

    assert run("--recover") == 0


def test_run_command_says_that_no_agent_only_stands_in(
    run: Callable[..., int], capsys: pytest.CaptureFixture[str]
) -> None:
    run()

    assert "stand-ins: none\n" in capsys.readouterr().out


def test_run_command_can_put_the_submission_elsewhere(
    run: Callable[..., int], tmp_path: Path
) -> None:
    run("--out", str(tmp_path / "mine.json"))

    assert len(json.loads((tmp_path / "mine.json").read_text("utf-8"))) == 3


def test_run_command_twice_on_one_service_is_refused(
    run: Callable[..., int], capsys: pytest.CaptureFixture[str]
) -> None:
    run()

    assert (run(folder="second"), "reset its state" in capsys.readouterr().err) == (2, True)


def test_run_command_recovering_a_finished_run_gives_the_same_submission(
    run: Callable[..., int], tmp_path: Path
) -> None:
    run()
    first = submission(tmp_path)
    run("--recover")

    assert submission(tmp_path) == first


def test_run_command_recovering_nothing_is_refused(run: Callable[..., int]) -> None:
    assert run("--recover") == 2


@pytest.mark.parametrize("more", [(), ("--recover",)])
def test_run_command_on_a_folder_in_use_is_refused(
    run: Callable[..., int],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    more: tuple[str, ...],
) -> None:
    with run_lock(tmp_path / "run", create=True):
        code = run(*more)

    assert (code, "another run is using" in capsys.readouterr().err) == (2, True)


def test_run_command_with_no_service_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], restore_process_hooks: None
) -> None:
    where = ["--service-url", "http://127.0.0.1:9", "--run-dir", str(tmp_path / "run")]
    code = main(["run", "--mode", "offline", *where])

    assert (code, "could not be reached" in capsys.readouterr().err) == (2, True)


def test_run_command_that_cannot_write_the_copy_says_so(
    run: Callable[..., int], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run("--out", str(tmp_path / "missing" / "mine.json"))

    assert (code, "it is in the run folder" in capsys.readouterr().err) == (1, True)


def test_run_command_stopped_by_hand_says_how_to_finish(
    run: Callable[..., int], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def stopped(*_: object, **__: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "work_queue", stopped)

    assert (run(), "--recover" in capsys.readouterr().err) == (130, True)


def test_run_command_with_a_call_left_open_does_not_report_success(
    run: Callable[..., int], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def one_left(*_: object, **__: object) -> Worked:
        report = RunReport(entries=(), interrupted=(), unfinished=(CallId("CALL-1"),))
        return Worked(
            report, tmp_path, ModelUse(), PersistenceReport("memory").history(finished=True)
        )

    monkeypatch.setattr(cli, "work_queue", one_left)

    assert run() == 1


def ended_with(**changes: object) -> Callable[..., object]:
    """A run that worked every call, and ended in the way given."""

    async def ended(*_: object, **__: object) -> Worked:
        whole = Worked(
            RunReport(entries=(), interrupted=(), unfinished=()),
            Path("submissions.json"),
            ModelUse(),
            PersistenceReport("postgres").history(finished=True),
        )
        return replace(whole, **changes)  # type: ignore[arg-type]

    return ended


def test_run_command_says_how_many_handoffs_a_person_must_check(
    run: Callable[..., int], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "work_queue", ended_with(unconfirmed=2))

    said = "handoffs to check: 2, listed in unconfirmed_handoffs.json\n"
    assert (run(), said in capsys.readouterr().out) == (0, True)


def test_run_command_with_every_handoff_confirmed_names_none_to_check(
    run: Callable[..., int], capsys: pytest.CaptureFixture[str]
) -> None:
    run()

    assert "handoffs to check: none\n" in capsys.readouterr().out


def test_run_command_says_what_a_recovery_can_still_add(
    run: Callable[..., int], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report = PersistenceReport("postgres")
    report.left_to_finish("the traces are in the database")
    monkeypatch.setattr(cli, "work_queue", ended_with(history=report.history(finished=True)))
    run()

    assert (
        "history: INCOMPLETE: the traces are in the database; "
        "to add what is missing, use --recover with the same --run-dir\n"
    ) in capsys.readouterr().out


def test_run_command_refused_leaves_nothing_to_recover_by_mistake(
    run: Callable[..., int], tmp_path: Path
) -> None:
    out = tmp_path / "mine.json"
    run("--out", str(out))
    good = out.read_text("utf-8")
    run(folder="second")

    code = run("--recover", "--out", str(out), folder="second")

    assert (code, out.read_text("utf-8") == good) == (2, True)


def test_run_command_says_how_many_answers_were_not_recorded(
    run: Callable[..., int], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run()
    held = json.loads((tmp_path / "run" / "models.json").read_text("utf-8"))

    assert (
        held["not_recorded"] > 0,
        f"no recorded answer: {held['not_recorded']}," in capsys.readouterr().out,
    ) == (True, True)


def test_run_command_offline_cannot_record(
    run: Callable[..., int], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run("--record-to", str(tmp_path / "kept"))

    assert (code, "nothing to record" in capsys.readouterr().err) == (2, True)


# The history a run leaves


def history(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "run" / "history.json").read_text("utf-8"))


def requests_traced(tmp_path: Path) -> list[tuple[str | None, str, str]]:
    lines = (tmp_path / "run" / "traces.jsonl").read_text("utf-8").splitlines()
    events = [TraceEvent.model_validate_json(line) for line in lines]
    return [
        (event.call_id, event.client.value, event.detail.operation)
        for event in events
        if isinstance(event.detail, RequestTrace)
    ]


def test_run_command_without_a_database_says_where_the_records_are(
    run: Callable[..., int], capsys: pytest.CaptureFixture[str]
) -> None:
    run()

    said = capsys.readouterr().out
    assert "records kept in: memory" in said and "history: complete\n" in said


def test_run_command_leaves_a_complete_history(run: Callable[..., int], tmp_path: Path) -> None:
    run()

    held = history(tmp_path)
    assert (held["storage"], held["finished"], held["complete"]) == ("memory", True, True)


def test_run_command_traces_line_up_with_the_audit_of_the_service(
    run: Callable[..., int], tmp_path: Path
) -> None:
    run()

    traced = Counter(
        (call or "", client, audited_as(operation))
        for call, client, operation in requests_traced(tmp_path)
    )
    assert traced == audit(tmp_path / "state.sqlite")


def audited_as(operation: str) -> str:
    """The service's own word for what a request asked for."""
    method, _, route = operation.partition(":")
    if method == "get":
        return "read"
    named = {"turns": "turn", "start": "call_started", "verify": "verification"}
    return named.get(route.rpartition("/")[2], "write")


def audit(state: Path) -> Counter[tuple[str, str, str]]:
    db = sqlite3.connect(state)
    try:
        return Counter(db.execute("SELECT call_id, client, event FROM audit").fetchall())
    finally:
        db.close()


def test_run_command_recovering_goes_on_with_the_same_run(
    run: Callable[..., int], tmp_path: Path
) -> None:
    run()
    first = history(tmp_path)["run_id"]
    run("--recover")

    assert history(tmp_path)["run_id"] == first


def test_run_command_recovering_keeps_the_traces_from_before(
    run: Callable[..., int], tmp_path: Path
) -> None:
    run()
    first = requests_traced(tmp_path)
    run("--recover")

    assert requests_traced(tmp_path)[: len(first)] == first


def test_run_command_recovering_a_run_that_was_cut_short_reports_a_gap(
    run: Callable[..., int], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run()
    held = {**history(tmp_path), "finished": False, "complete": False}
    (tmp_path / "run" / "history.json").write_text(json.dumps(held), "utf-8")
    run("--recover")

    assert "history: INCOMPLETE: the run was cut short" in capsys.readouterr().out


def made_before_histories(tmp_path: Path) -> None:
    """A run folder as it was before VOI-9: results and journal, and nothing about a history."""
    for name in ("history.json", "traces.jsonl"):
        (tmp_path / "run" / name).unlink()


def test_run_command_recovers_a_run_from_before_histories(
    run: Callable[..., int], tmp_path: Path
) -> None:
    run()
    first = submission(tmp_path)
    made_before_histories(tmp_path)

    assert (run("--recover"), submission(tmp_path)) == (0, first)


def test_run_command_recovering_a_run_from_before_histories_reports_a_gap(
    run: Callable[..., int], tmp_path: Path
) -> None:
    run()
    made_before_histories(tmp_path)
    run("--recover")

    held = history(tmp_path)
    assert (held["storage"], held["complete"], held["notes"]) == (
        "memory",
        False,
        ["the run began before the desk kept a history, so its earlier part is missing"],
    )


def test_run_command_does_not_move_a_run_from_before_histories_into_a_database(
    run: Callable[..., int],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run()
    made_before_histories(tmp_path)
    use_a_database(monkeypatch)

    assert (run("--recover"), "began without a database" in capsys.readouterr().err) == (2, True)


def test_run_command_does_not_move_a_run_into_a_database(
    run: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run()
    use_a_database(monkeypatch)

    assert (run("--recover"), "began without a database" in capsys.readouterr().err) == (2, True)


# The database


def use_a_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """One that nothing listens on."""
    address = "postgresql://someone:hunter2@127.0.0.1:9/desk"
    monkeypatch.setenv("DESK_DATABASE__URL", address)
    monkeypatch.setenv("DESK_DATABASE__TRACE_READER_URL", address)
    monkeypatch.setenv("DESK_DATABASE__CONNECT_TIMEOUT_SECONDS", "1")


def test_run_command_with_a_database_it_cannot_reach_works_no_call(
    run: Callable[..., int],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    use_a_database(monkeypatch)

    code, said = run(), capsys.readouterr().err

    assert (code, "database error" in said, "hunter2" in said) == (2, True, False)


def test_run_command_with_a_database_it_cannot_reach_touches_no_call(
    run: Callable[..., int], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_a_database(monkeypatch)
    run()

    assert not audit(tmp_path / "state.sqlite")


def test_init_db_command_without_an_admin_login_says_so(
    url: str, capsys: pytest.CaptureFixture[str], restore_process_hooks: None
) -> None:
    code = main(["init-db", "--mode", "offline", "--service-url", url])

    assert (code, "DESK_DATABASE__ADMIN_URL" in capsys.readouterr().err) == (2, True)


def test_run_command_with_no_new_incident_says_so(
    run: Callable[..., int], capsys: pytest.CaptureFixture[str]
) -> None:
    run()

    assert "incident emails: none\n" in capsys.readouterr().out


def left_unsent(folder: Path) -> None:
    """As a run that was cut short would have it."""
    held = [WAITING.model_dump(mode="json")]
    (folder / "incident_emails.json").write_text(json.dumps(held), "utf-8")


def test_run_command_recovering_sends_the_email_that_was_left(
    run: Callable[..., int], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run()
    left_unsent(tmp_path / "run")
    run("--recover")

    said = "incident emails: 1 sent (pretend only: real messages are off)\n"
    assert said in capsys.readouterr().out


def test_run_command_saves_the_submission_before_it_waits_for_an_email(
    run: Callable[..., int], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved: list[bool] = []

    async def finish(_: Notifier) -> None:
        saved.append((tmp_path / "run" / "submissions.json").exists())

    monkeypatch.setattr(Notifier, "finish", finish)
    run()

    assert saved == [True]
