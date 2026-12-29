"""`python -m harness openings` reads every opening and says what was missed."""

import json
from pathlib import Path

import pytest
from support.small_queue import write_small_queue

from harness.__main__ import main
from harness.opening_scores import Scores


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder, _ = write_small_queue(tmp_path_factory.mktemp("openings"), "S02", "A03", "I02")
    return folder


@pytest.fixture
def where(data: Path, tmp_path: Path) -> list[str]:
    places = {"data": data, "recordings": tmp_path / "kept", "out": tmp_path / "out"}
    return ["openings", *(part for name, p in places.items() for part in (f"--{name}", str(p)))]


def test_openings_command_lists_every_miss(
    where: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main([*where, "--mode", "offline", "--model", "first"])
    held = json.loads((tmp_path / "out" / "scores.json").read_text("utf-8"))
    printed = capsys.readouterr().out

    assert (code, [miss["call_id"] in printed for miss in held["misses"]]) == (
        0,
        [True] * len(held["misses"]),
    )


def test_openings_command_totals_name_no_call(
    where: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main([*where, "--mode", "offline", "--model", "first", "--totals"])
    kept = "".join(p.read_text("utf-8") for p in (tmp_path / "out").glob("scores.json"))

    assert "CALL-" not in capsys.readouterr().out + kept


def test_openings_command_live_says_what_it_would_cost_first(
    where: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    code = main([*where, "--mode", "live", "--model", "backup"])

    assert (code, "3 paid requests" in capsys.readouterr().out) == (2, True)


def test_openings_command_other_data_needs_its_own_recordings(
    data: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    options = ["--data", str(data), "--mode", "offline", "--model", "first"]

    with pytest.raises(SystemExit):
        main(["openings", *options, "--out", str(tmp_path / "out")])

    assert "--recordings" in capsys.readouterr().err


def test_openings_command_says_how_much_was_never_read(
    where: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An outage has to look different from a model that reads badly."""
    models = {"answered": {}, "unanswered": 5, "not_recorded": 1}
    calls = {"CALL-B001": None, "CALL-B002": None, "CALL-B003": {"facts": {"needs": []}}}
    held = {"calls": calls, "models": models, "late": 0}
    monkeypatch.setattr("harness.openings.openings_app", lambda *_, **__: held)
    monkeypatch.setattr("harness.openings.score", lambda *_: Scores({}, ()))
    main([*where, "--mode", "live", "--model", "first", "--yes"])
    printed = capsys.readouterr().out.splitlines()

    assert [line for line in printed if line.startswith(("failed", "not started"))] == [
        "failed:        4 requests got no usable answer, scored as missed",
        "not started:   2 calls, scored as missed",
    ]


def test_openings_command_scores_a_person_by_the_companys_own_list(
    where: list[str], data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = []
    monkeypatch.setattr(
        "harness.openings.score", lambda *all_: given.append(all_) or Scores({}, ())
    )
    main([*where, "--mode", "offline", "--model", "first"])
    employees = json.loads((data / "dataset.json").read_text("utf-8"))["employees"].values()

    assert given[0][2] == {each["employee_number"]: each["employee_id"] for each in employees}


def test_openings_command_a_run_that_could_not_be_made_fails(
    where: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_CALLS__AT_ONCE", "none")

    assert main([*where, "--mode", "offline", "--model", "first"]) == 2
