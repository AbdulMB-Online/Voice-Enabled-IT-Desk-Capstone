"""`deskagent live CALL-B033`, as a person would start it, with no vendor and no microphone."""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import pytest
from pydantic import SecretStr
from support.broken_service import broken_service
from support.clouds import KEY, as_json, azure_says, bedrock_says
from support.gateway import speech
from support.service import mock_service
from support.small_queue import write_queue

from deskagent import cli
from deskagent.adapters.fake.voice import FakeVoice
from deskagent.bootstrap import Worked, work_live_call
from deskagent.cli import main
from deskagent.contracts import CallerEvent, HangupEvent, Hypothesis, SpeechEvent
from deskagent.ports import Heard
from deskagent.settings import Settings

VERBATIM = "my cat sat on the purple keyboard"
Live = Callable[..., int]


@pytest.fixture
def person() -> FakeVoice:
    """Says one thing nobody can work with, and then nothing more."""
    return FakeVoice([Heard((speech(VERBATIM),))])


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / "state.sqlite"


@pytest.fixture
def url(tmp_path: Path, state: Path) -> Iterator[str]:
    data, _ = write_queue(tmp_path, ["CALL-B033", "CALL-B040"])
    with mock_service(data, state) as address:
        yield address


@pytest.fixture
def live(
    url: str,
    person: FakeVoice,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    restore_process_hooks: None,
) -> Iterator[Live]:
    """Every model answers something useless, so the call goes on without them."""

    @asynccontextmanager
    async def open_voice(_: Settings, invite: Callable[[str], None]) -> AsyncIterator[FakeVoice]:
        invite("http://127.0.0.1:8790")
        yield person

    ready = '{"ready": true}'
    monkeypatch.setattr(cli, "browser_voice", open_voice)
    with (
        broken_service(as_json(200, azure_says(ready))) as azure,
        broken_service(as_json(200, bedrock_says(ready))) as bedrock,
    ):
        for name, value in {
            "AZURE__ENDPOINT": azure.url,
            "AZURE__API_KEY": KEY,
            "BEDROCK__ENDPOINT": bedrock.url,
            "BEDROCK__API_KEY": KEY,
            "BEDROCK__SIGN_IN": "api_key",
            "VOICE__VENDORS_APPROVED": "true",
            "VOICE__DEEPGRAM__API_KEY": KEY,
            "VOICE__AZURE__API_KEY": KEY,
            "VOICE__AZURE__REGION": "eastus",
            "VOICE__RUNS_FOLDER": str(tmp_path / "live"),
        }.items():
            monkeypatch.setenv(f"DESK_{name}", value)

        def start(call: str = "CALL-B033", mode: str = "live") -> int:
            return main(["live", call, "--mode", mode, "--service-url", url])

        yield start


def runs(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "live").iterdir())


def test_live_command_works_that_one_call(live: Live, tmp_path: Path) -> None:
    code = live()
    entries = json.loads((runs(tmp_path)[0] / "submissions.json").read_text("utf-8"))

    assert (code, [entry["call_id"] for entry in entries]) == (0, ["CALL-B033"])


def test_live_command_compares_no_faults_as_one_call_can_match_none(
    live: Live, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_SIGNALS__MODE", "advisory")
    live()

    assert not (runs(tmp_path)[0] / "possible_incidents.json").exists()


def test_live_command_gives_the_address_of_the_page(
    live: Live, capsys: pytest.CaptureFixture[str]
) -> None:
    live()

    assert "open http://127.0.0.1:8790 in a browser" in capsys.readouterr().out


def test_live_command_leaves_every_other_call_alone(live: Live, state: Path) -> None:
    live()
    db = sqlite3.connect(state)

    assert db.execute("SELECT DISTINCT call_id FROM calls").fetchall() == [("CALL-B033",)]


def test_live_command_makes_a_new_folder_every_time(live: Live, tmp_path: Path) -> None:
    live()
    live("CALL-B040")

    assert len(runs(tmp_path)) == 2


def test_live_command_tells_the_line_the_sites_before_the_call(
    live: Live, person: FakeVoice
) -> None:
    live()

    assert {"Marlow Quay", "Cobalt Court"} <= set(person.names)


def test_live_command_ends_the_call_and_the_line(
    live: Live, person: FakeVoice, state: Path
) -> None:
    live()
    kept = sqlite3.connect(state).execute("SELECT state FROM calls").fetchone()[0]

    assert (json.loads(kept)["ended"], bool(person.closed)) == (True, True)


@pytest.mark.parametrize("said", [(HangupEvent(),), (speech("hello"), HangupEvent())])
def test_live_command_closes_a_call_the_person_left(
    live: Live, person: FakeVoice, state: Path, said: tuple[CallerEvent, ...]
) -> None:
    person.answers = [Heard(said)] * 9
    live()
    kept = sqlite3.connect(state).execute("SELECT state FROM calls").fetchone()[0]

    assert json.loads(kept)["ended"]


def test_live_command_keeps_no_word_the_person_said(
    live: Live, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    live()
    kept = [path.read_text("utf-8") for path in runs(tmp_path)[0].rglob("*") if path.is_file()]
    shown = capsys.readouterr()

    assert not any(VERBATIM in text for text in (*kept, shown.out, shown.err))


def test_live_command_keeps_no_password_the_person_said(
    live: Live, person: FakeVoice, tmp_path: Path, state: Path
) -> None:
    said = Hypothesis(text=SecretStr("my password is Harvest77"), confidence=0.9)
    person.answers = [Heard((SpeechEvent(barge_in=False, nbest=(said,)),))]
    live()
    files = [path for path in runs(tmp_path)[0].rglob("*") if path.is_file()]

    assert not any(b"Harvest77" in path.read_bytes() for path in (*files, state))


def test_live_command_twice_on_the_same_call_is_refused(
    live: Live, capsys: pytest.CaptureFixture[str]
) -> None:
    live()
    code, said = live(), capsys.readouterr().err

    assert (code, "already started" in said, "--recover" in said) == (2, True, False)


def test_live_command_never_ends_a_call_another_session_took(
    live: Live,
    person: FakeVoice,
    url: str,
    state: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Both opened their pages, and the other one's person joined first."""

    @asynccontextmanager
    async def joined_too_late(_: Settings, invite: object) -> AsyncIterator[FakeVoice]:
        start = Request(f"{url}/v1/calls/CALL-B033/start", data=b"{}", method="POST")
        start.add_header("Content-Type", "application/json")
        await asyncio.to_thread(lambda: urlopen(start).close())
        yield person

    monkeypatch.setattr(cli, "browser_voice", joined_too_late)
    code = live()
    kept = sqlite3.connect(state).execute("SELECT state FROM calls").fetchone()[0]

    assert (code, json.loads(kept).get("ended", False), person.asked) == (2, False, [])


@pytest.mark.parametrize("to_check", [0, 1])
def test_live_command_says_whether_a_person_must_check_a_handoff(
    live: Live,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    to_check: int,
) -> None:
    """With the whole path, because the command chose the folder itself."""

    async def ended(*given: Any) -> Worked:
        return replace(await work_live_call(*given), unconfirmed=to_check)

    monkeypatch.setattr(cli, "work_live_call", ended)
    live()
    listed = runs(tmp_path)[0] / "unconfirmed_handoffs.json"
    said = f"1, listed in {listed}" if to_check else "none"

    assert f"handoffs to check: {said}\n" in capsys.readouterr().out


def test_live_command_for_a_call_the_service_does_not_have_is_refused(
    live: Live, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (live("CALL-B999"), "no call with that ID" in capsys.readouterr().err) == (2, True)


def test_live_command_offline_is_refused_before_anything_is_made(
    live: Live, tmp_path: Path
) -> None:
    assert (live(mode="offline"), (tmp_path / "live").exists()) == (2, False)


def test_live_command_before_the_vendors_are_approved_is_refused(
    live: Live, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DESK_VOICE__VENDORS_APPROVED", "false")

    assert (live(), (tmp_path / "live").exists()) == (2, False)


def test_live_command_stopped_by_hand_says_the_call_is_over(
    live: Live, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def stopped(*_: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "work_live_call", stopped)

    assert (live(), "not finished" in capsys.readouterr().err) == (130, True)
