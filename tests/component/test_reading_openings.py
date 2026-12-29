"""`deskagent read-openings`: only the opening of each call, read by one model or its recordings."""

import json
import sqlite3
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

import pytest
from support.broken_service import broken_service, in_turn
from support.clouds import KEY, as_json, azure_says, bedrock_says
from support.service import VIOLATIONS, mock_service
from support.small_queue import write_small_queue
from support.triage_facts import DATASET

from deskagent.cli import main

READY = '{"ready": true}'
SCENARIOS = ("S02", "A03", "I02")

Read = Callable[..., tuple[int, dict[str, Any]]]


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / "state.sqlite"


@pytest.fixture
def url(tmp_path: Path, state: Path) -> Iterator[str]:
    data, _ = write_small_queue(tmp_path, *SCENARIOS)
    with mock_service(data, state) as address:
        yield address


def repeats_the_caller(request: BaseHTTPRequestHandler, asked: dict[str, Any]) -> None:
    """A model that finds one need, and copies out all of it."""
    question = json.loads(asked["messages"][-1]["content"])
    words = {"needs": [{"statement": question["guesses"][0]["text"]}]}
    as_json(200, azure_says(json.dumps(words)))(request)


@pytest.fixture
def read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, restore_process_hooks: None) -> Read:
    def go(service: str, mode: str = "offline", **changes: str) -> tuple[int, dict[str, Any]]:
        out = tmp_path / "read.json"
        where = {"model": "first", "recordings": str(tmp_path / "kept"), "out": str(out)} | changes
        options = [part for name, value in where.items() for part in (f"--{name}", value)]
        code = main(["read-openings", "--mode", mode, "--service-url", service, *options])
        return code, json.loads(out.read_text("utf-8")) if out.exists() else {}

    return go


@pytest.fixture
def clouds(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Azure answers. Gives the bodies it was sent."""
    seen: list[str] = []

    def answer(request: BaseHTTPRequestHandler) -> None:
        body = azure.bodies[-1]
        seen.append(body)
        if len(seen) == 1:
            as_json(200, azure_says(READY))(request)
        else:
            repeats_the_caller(request, json.loads(body))

    down = as_json(200, bedrock_says(READY))
    with broken_service(answer) as azure, broken_service(in_turn(down)) as bedrock:
        monkeypatch.setenv("DESK_AZURE__ENDPOINT", azure.url)
        monkeypatch.setenv("DESK_AZURE__API_KEY", KEY)
        monkeypatch.setenv("DESK_BEDROCK__ENDPOINT", bedrock.url)
        monkeypatch.setenv("DESK_BEDROCK__API_KEY", KEY)
        monkeypatch.setenv("DESK_CALLS__AT_ONCE", "1")
        yield seen


def spoken(call_id: str) -> str:
    return str(DATASET["scripts"][call_id]["opening"][0]["text"])


def statements(held: dict[str, Any]) -> dict[str, list[str]]:
    return {
        call: [need["statement"] for need in read["facts"]["needs"]]
        for call, read in held["calls"].items()
    }


def test_read_openings_counts_what_nobody_has_recorded(url: str, read: Read) -> None:
    code, held = read(url)

    assert (code, held["models"]["not_recorded"]) == (0, 3)


def test_read_openings_with_no_answer_keeps_the_callers_words(url: str, read: Read) -> None:
    _, held = read(url)

    assert statements(held) == {call: [spoken(call)] for call in held["calls"]}


def test_read_openings_only_starts_each_call(url: str, read: Read, state: Path) -> None:
    read(url)
    with sqlite3.connect(state) as db:
        events = {event for (event,) in db.execute("SELECT event FROM audit")}
        written = db.execute("SELECT COUNT(*) FROM writes").fetchone()[0]

    assert (events & set(VIOLATIONS), written) == (set(), 0)


def test_read_openings_live_asks_one_question_for_each_call(
    url: str, read: Read, clouds: list[str]
) -> None:
    code, held = read(url, "live")

    assert (code, len(clouds) - 1, held["models"]["answered"]) == (0, 3, {"azure.gpt-6-luna": 3})


def test_read_openings_recorded_answers_replay_offline(
    url: str, read: Read, clouds: list[str], tmp_path: Path
) -> None:
    _, live = read(url, "live")
    data = tmp_path / "data"
    with mock_service(data, tmp_path / "again.sqlite") as fresh:
        _, replayed = read(fresh)

    assert (replayed["models"]["not_recorded"], replayed["calls"]) == (0, live["calls"])


def test_read_openings_no_answer_was_late(url: str, read: Read, clouds: list[str]) -> None:
    _, held = read(url, "live")

    assert held["late"] == 0


def test_read_openings_answers_too_slow_for_a_call_are_counted(
    url: str, read: Read, clouds: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_MODELS__SHORTEST_TRY_SECONDS", "0.0001")
    monkeypatch.setenv("DESK_MODELS__ROLES__CONVERSATION__DEADLINE_SECONDS", "0.0002")
    monkeypatch.setenv("DESK_MODELS__ROLES__CONVERSATION__FALLBACK_RESERVE_SECONDS", "0.0001")

    _, held = read(url, "live")

    assert held["late"] == 3


def test_read_openings_refuses_a_service_that_was_worked(url: str, read: Read) -> None:
    read(url)

    assert read(url)[0] == 2


def test_read_openings_call_that_cannot_be_started_does_not_stop_the_others(
    tmp_path: Path, read: Read
) -> None:
    data, _ = write_small_queue(tmp_path, *SCENARIOS)
    lost = json.loads((data / "dataset.json").read_text("utf-8"))["calls"][0]["call_id"]
    dead = (f"/v1/calls/{lost}/start",)
    with mock_service(data, tmp_path / "state.sqlite", dead_paths=dead) as service:
        code, held = read(service)

    assert (code, [call for call, made in held["calls"].items() if made is None]) == (1, [lost])


def test_read_openings_other_file_trouble_is_not_blamed_on_out(
    read: Read, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fails(*_: object) -> None:
        raise PermissionError("private/path")

    monkeypatch.setattr("deskagent.cli.read_call_openings", fails)
    read("http://127.0.0.1:1")

    assert "run error: the openings were not read: PermissionError" in capsys.readouterr().err


def test_read_openings_out_that_cannot_be_written_is_named(
    url: str, read: Read, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    read(url, out=str(tmp_path / "missing" / "read.json"))

    assert "--out cannot be written" in capsys.readouterr().err
