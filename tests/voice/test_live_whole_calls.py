"""Build-set calls worked live: the app's own agents, graph and guardrails over the mock service,
with a person on the line who reads from the card (VOI-12)."""

import asyncio
import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support.gateway import speech
from support.live_person import LivePerson
from support.opening_model import opening_model
from support.service import mock_service
from support.small_queue import write_queue
from support.spoken_run import work_all
from support.triage_facts import LABELS

from deskagent.contracts import NoInputEvent
from deskagent.ports import Heard, SpeechLost, SpeechSwitched

from evaluate import evaluate  # isort: skip  (tools/, put on the path by support.service)

CITATIONS = {"citations_valid", "required_evidence"}  # VOI-24 adds them
CALLS = {
    "CALL-B040": "interrupts to change the building, and joins a shared problem",
    "CALL-B046": "interrupts to change how many are affected",
    "CALL-B143": "interrupts: another ticket",
    "CALL-B148": "corrects the workspace twice",
    "CALL-B203": "interrupts to cancel the note",
    "CALL-B205": "interrupts: wrong ticket",
    "CALL-B213": "says no to the note",
    "CALL-B179": "keys in the employee number",
    "CALL-B351": "agrees to a note",
    "CALL-B036": "the write times out",
    "CALL-B012": "the push is denied",
    "CALL-B020": "the ticket is somebody else's",
    "CALL-B117": "a password was shared",
}


class Played:
    def __init__(self, folder: Path, call_id: str, person: LivePerson) -> None:
        data, _ = write_queue(folder, [call_id])
        self.call_id, self.state = call_id, folder / "state.sqlite"
        self.world = json.loads((data / "dataset.json").read_text("utf-8"))
        with mock_service(data, self.state) as url:
            self.entries = asyncio.run(work_all(url, folder / "run", opening_model, line=person))
        self.voice = person.voice

    @property
    def entry(self) -> dict[str, Any]:
        return self.entries[0]

    def failed_checks(self) -> list[str]:
        labels = {self.call_id: LABELS[self.call_id]}
        scored = evaluate(self.world, labels, self.entries, self.state)
        checks = scored["per_call"][0]["checks"]
        return [name for name, passed in checks.items() if not passed and name not in CITATIONS]

    def writes(self) -> list[str]:
        db = sqlite3.connect(self.state)
        try:
            return [kind for (kind,) in db.execute("SELECT kind FROM writes ORDER BY seq")]
        finally:
            db.close()


@pytest.fixture
def play(tmp_path: Path) -> Callable[..., Played]:
    def start(call_id: str, instead: Callable[[str], Heard | None] = lambda _: None) -> Played:
        return Played(tmp_path, call_id, LivePerson(instead))

    return start


def at_the_write(*answers: Heard | Exception) -> Callable[[str], Heard | None]:
    """Other answers to the question about the write. After those, the card again."""
    left = list(answers)

    def instead(words: str) -> Heard | None:
        if not words.endswith("Shall I do that?") or not left:
            return None
        return left.pop(0)  # type: ignore[return-value]

    return instead


@pytest.mark.parametrize("call_id", CALLS, ids=lambda call_id: f"{call_id}: {CALLS[call_id]}")
def test_live_call_ends_as_the_same_call_does_in_a_scored_run(
    call_id: str, play: Callable[..., Played]
) -> None:
    assert play(call_id).failed_checks() == []


# The person leaves the card


def test_live_no_writes_nothing_though_the_script_says_yes(play: Callable[..., Played]) -> None:
    no = Heard((speech("no thank you"),))

    assert play("CALL-B351", at_the_write(no)).writes() == []


def test_live_yes_that_the_script_refuses_is_handed_off(play: Callable[..., Played]) -> None:
    yes = Heard((speech("yes please"),))

    played = play("CALL-B213", at_the_write(yes, yes, yes))

    assert (played.writes(), played.entry["next_owner"]) == (["handoff"], "Q-APP-FOLLOWUP")


def test_live_question_cut_off_by_a_switch_is_asked_again_and_then_written(
    play: Callable[..., Played],
) -> None:
    played = play("CALL-B351", at_the_write(SpeechSwitched(), Heard((speech("yes please"),))))
    asked = [each.words for each in played.voice.asked if "Shall I do that?" in each.words]

    assert (len(asked), asked[0] == asked[-1], played.failed_checks()) == (2, True, [])


def test_live_call_whose_speech_is_lost_at_the_write_is_handed_off_and_closed(
    play: Callable[..., Played],
) -> None:
    played = play("CALL-B351", at_the_write(SpeechLost()))

    assert (played.writes(), played.entry["next_owner"], played.voice.apologies) == (
        ["handoff"],
        "Q-APP-FOLLOWUP",
        1,
    )


@pytest.mark.parametrize(("ends", "apologies"), [("lose", 1), ("leave", 0)])
def test_live_line_that_ends_between_the_yes_and_its_write_writes_nothing(
    tmp_path: Path, ends: str, apologies: int
) -> None:
    """No question is asked in between, so only the gateway's last check can find out."""

    def yes_and_then_gone(words: str) -> Heard | None:
        if not words.endswith("Shall I do that?"):
            return None
        asyncio.get_running_loop().call_soon(getattr(person.voice, ends))
        return Heard((speech("yes go ahead"),))

    person = LivePerson(yes_and_then_gone)
    played = Played(tmp_path, "CALL-B351", person)

    assert (played.writes(), played.entry["next_owner"], played.voice.apologies) == (
        ["handoff"],
        "Q-APP-FOLLOWUP",
        apologies,
    )


def test_live_yes_to_the_app_after_two_silences_hands_the_call_off(tmp_path: Path) -> None:
    def quiet_then_yes(words: str) -> Heard | None:
        if "support app instead" in words:
            return Heard((speech("yes please"),))
        return Heard((NoInputEvent(),))

    played = Played(tmp_path, "CALL-B351", LivePerson(quiet_then_yes))

    assert (played.writes(), played.entry["next_owner"], len(played.voice.asked)) == (
        ["handoff"],
        "Q-APP-FOLLOWUP",
        3,
    )


def test_live_digits_typed_on_the_page_are_the_employee_number(play: Callable[..., Played]) -> None:
    assert any(each.keypad for each in play("CALL-B179").voice.asked)
