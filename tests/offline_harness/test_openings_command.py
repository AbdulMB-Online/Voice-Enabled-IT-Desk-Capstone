"""`python -m harness openings` reads every opening and says what was missed."""

import json
from pathlib import Path

import pytest
from support.small_queue import write_small_queue

from harness.__main__ import main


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


def test_openings_command_a_run_that_could_not_be_made_fails(
    where: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_CALLS__AT_ONCE", "none")

    assert main([*where, "--mode", "offline", "--model", "first"]) == 2
