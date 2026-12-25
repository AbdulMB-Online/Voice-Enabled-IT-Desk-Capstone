"""`deskagent run` against the mock service, as a person would start it."""

import json
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from support.service import mock_service
from support.small_queue import write_small_queue

from deskagent import cli
from deskagent.adapters.files import run_lock
from deskagent.bootstrap import Worked
from deskagent.cli import main
from deskagent.contracts import CallId
from deskagent.observability.model_report import ModelUse
from deskagent.orchestration.queue_runner import RunReport

SCENARIOS = ("V03", "S02", "A03")


@pytest.fixture
def url(tmp_path: Path) -> Iterator[str]:
    data, _ = write_small_queue(tmp_path, *SCENARIOS)
    with mock_service(data, tmp_path / "state.sqlite") as address:
        yield address


@pytest.fixture
def run(url: str, tmp_path: Path, restore_process_hooks: None) -> Callable[..., int]:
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


def test_run_command_names_the_agents_that_only_stand_in(
    run: Callable[..., int], capsys: pytest.CaptureFixture[str]
) -> None:
    run()

    assert "stand-ins: critic\n" in capsys.readouterr().out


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
        return Worked(report, tmp_path, ModelUse())

    monkeypatch.setattr(cli, "work_queue", one_left)

    assert run() == 1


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
