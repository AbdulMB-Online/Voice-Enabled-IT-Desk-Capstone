"""A live run and the model check, as a person would start them, against local stand-in clouds."""

import json
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from support.broken_service import Behaviour, Broken, broken_service, in_turn
from support.clouds import KEY, as_json, azure_says, bedrock_says
from support.models_config import URL
from support.service import mock_service
from support.small_queue import write_small_queue

from deskagent.cli import main

READY = '{"ready": true}'
UP = as_json(200, azure_says(READY))
BACKUP_UP = as_json(200, bedrock_says(READY))
DOWN = as_json(503, {"error": {"message": f"the key {KEY} was refused"}})

Start = Callable[[Behaviour, Behaviour, list[str]], tuple[int, Broken, Broken]]


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch, restore_process_hooks: None) -> Start:
    def go(azure: Behaviour, bedrock: Behaviour, command: list[str]) -> tuple[int, Broken, Broken]:
        with broken_service(azure) as one, broken_service(bedrock) as two:
            monkeypatch.setenv("DESK_AZURE__ENDPOINT", one.url)
            monkeypatch.setenv("DESK_AZURE__API_KEY", KEY)
            monkeypatch.setenv("DESK_BEDROCK__ENDPOINT", two.url)
            monkeypatch.setenv("DESK_BEDROCK__API_KEY", KEY)
            monkeypatch.setenv("DESK_BEDROCK__SIGN_IN", "api_key")
            return main([command[0], "--mode", "live", *command[1:]]), one, two

    return go


@pytest.fixture
def service(tmp_path: Path) -> Iterator[str]:
    data, _ = write_small_queue(tmp_path, "V03", "S02", "A03")
    with mock_service(data, tmp_path / "state.sqlite") as address:
        yield address


def test_check_models_prints_each_model(start: Start, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, _ = start(UP, DOWN, ["check-models", "--service-url", URL])

    assert (code, capsys.readouterr().out.splitlines()) == (
        0,
        [
            "azure.gpt-6-luna: ok",
            "azure.gpt-6.1-terra: ok",
            "azure.gpt-6.2-sol: ok",
            "bedrock.anthropic.claude-haiku-5-5: unreachable",
            "bedrock.anthropic.claude-opus-5-5: unreachable",
            "bedrock.anthropic.claude-sonnet-5-5: unreachable",
        ],
    )


def test_check_models_fails_when_a_role_has_none(start: Start) -> None:
    assert start(DOWN, DOWN, ["check-models", "--service-url", URL])[0] == 2


def test_check_models_offline_has_nothing_to_check(restore_process_hooks: None) -> None:
    assert main(["check-models", "--mode", "offline", "--service-url", URL]) == 2


def test_live_run_with_no_working_model_can_be_started_again(
    start: Start, service: str, tmp_path: Path
) -> None:
    where = ["run", "--service-url", service, "--run-dir", str(tmp_path / "run")]

    codes = [start(DOWN, DOWN, where)[0], start(UP, BACKUP_UP, where)[0]]

    assert codes == [2, 0]


def test_live_run_shows_no_key_when_every_model_fails(
    start: Start, service: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    start(DOWN, DOWN, ["run", "--service-url", service, "--run-dir", str(tmp_path / "run")])
    shown = capsys.readouterr()

    assert ("no working model" in shown.err, KEY in shown.out + shown.err) == (True, False)


def test_live_run_finishes_every_call_when_the_first_cloud_dies(
    start: Start, service: str, tmp_path: Path
) -> None:
    unsure = as_json(200, bedrock_says('{"answer": "unsure"}'))
    where = ["run", "--service-url", service, "--run-dir", str(tmp_path / "run")]
    code, _, _ = start(in_turn(UP, UP, UP, DOWN), in_turn(*[BACKUP_UP] * 3, unsure), where)
    entries = json.loads((tmp_path / "run" / "submissions.json").read_text("utf-8"))

    assert (code, len(entries)) == (0, 3)
