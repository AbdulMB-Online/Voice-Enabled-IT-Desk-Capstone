"""Whole runs with new incidents, while ClickSend works and while it fails (VOI-17).

Build-set calls, the app's own wiring and its ClickSend adapter, against a pretend ClickSend on
this computer. Only Conversation and the models are scripted.
"""

import asyncio
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from support.call_agents import ScriptedConversation, ScriptedTeam
from support.clicksend import (
    ADDRESS,
    KEY,
    PHONE,
    USERNAME,
    ClickSendServer,
    Fault,
    clicksend_server,
    notifier_settings,
)
from support.critic import CONFIG, SaysYes
from support.incident_facts import AnswerKey
from support.incident_facts import facts as incident_facts
from support.notices import OPENED
from support.service import VIOLATIONS, mock_service
from support.small_queue import write_queue
from support.stores import INFO
from support.triage_facts import DATASET

from deskagent.adapters.files import FileBanner, create_run
from deskagent.adapters.memory import MemoryOutbox
from deskagent.agents.critic import Critic
from deskagent.agents.identity import Identity
from deskagent.agents.plugged_in import PluggedInTicket, PluggedInTriage
from deskagent.agents.triage_config import load_triage_config
from deskagent.bootstrap import make_runner, open_backing
from deskagent.contracts import Agent, CallFacts
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.settings import load_settings

# New incidents. The service loses its answer to the last one, which is then looked up.
CALLS = ["CALL-B016", "CALL-B065", "CALL-B098", "CALL-B196", "CALL-B060"]
QUICK = {
    "finish_seconds": 1.5,
    "look_after_seconds": 0.05,
    "backoff": {"base_seconds": 0.02, "cap_seconds": 0.1},
    "breaker": {
        "failures_in_a_row": 5,
        "window": 20,
        "failure_rate": 0.5,
        "open_seconds": 0.2,
    },
}


def agents(setup: CallSetup) -> CallAgents:
    ports_for, script = setup.ports_for, DATASET["scripts"][setup.call_id]
    number = DATASET["employees"][script["caller"]]["employee_number"]
    said = {"value": number, "status": "confirmed", "turn": 1}
    facts = CallFacts.model_validate(
        incident_facts(setup.call_id).model_dump() | {"employee_number": said}
    )
    llm = AnswerKey(script["truth"]["needs"][0]["symptom"])
    return CallAgents(
        conversation=ScriptedConversation(ports_for(Agent.CONVERSATION), facts),
        identity=Identity(ports_for(Agent.IDENTITY)),
        triage=PluggedInTriage(ports_for(Agent.TRIAGE), llm, load_triage_config(), setup.book),
        ticket=PluggedInTicket(ports_for(Agent.TICKET), setup.call_id, setup.book),
        critic=Critic(ports_for(Agent.CRITIC), SaysYes(), CONFIG, setup.book),
    )


@dataclass(frozen=True)
class Ended:
    clicksend: ClickSendServer
    entries: list[dict[str, Any]]
    folder: Path
    state: Path

    def ask(self, query: str) -> list[Any]:
        db = sqlite3.connect(self.state)
        try:
            return [row[0] for row in db.execute(query).fetchall()]
        finally:
            db.close()

    @property
    def incidents(self) -> list[str]:
        return sorted(self.ask("SELECT ref FROM writes WHERE kind = 'incident'"))

    @property
    def emailed(self) -> list[str]:
        """The incident number in the subject of each email ClickSend took."""
        return sorted(
            email["subject"].split("[")[1].split("/")[0] for email in self.clicksend.emails
        )

    def held(self, name: str) -> Any:
        return json.loads((self.folder / name).read_text("utf-8"))


HEALTHY, DOWN, ANSWERS_LOST, REFUSING = "healthy", "down", "answers lost", "refusing"
FAULTS = {
    HEALTHY: None,
    DOWN: Fault.LOST_UNSENT,
    ANSWERS_LOST: Fault.LOST_SENT,
    REFUSING: Fault.BAD_KEY,
}


class Runs:
    """Each kind of run is worked once, and every test looks at the same one."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._ended: dict[str, Ended] = {}

    def of(self, kind: str) -> Ended:
        if kind not in self._ended:
            self._ended[kind] = self._work(kind)
        return self._ended[kind]

    def _work(self, kind: str) -> Ended:
        folder = self._folder / kind.replace(" ", "-")
        folder.mkdir()
        data, _ = write_queue(folder, CALLS)
        state = folder / "state.sqlite"
        with mock_service(data, state) as url, clicksend_server() as clicksend:
            clicksend.always = FAULTS[kind]
            # Looking and text messages work, unless all of email is down.
            clicksend.always_on = "/v3/email" if kind == DOWN else "/v3/email/send"
            entries = asyncio.run(work(url, clicksend.url, folder / "run"))
        return Ended(clicksend, entries, folder / "run", state)


async def work(url: str, clicksend: str, folder: Path) -> list[dict[str, Any]]:
    settings = load_settings(mode="offline", service_url=url)
    settings = settings.model_copy(update={"notifier": notifier_settings(clicksend, **QUICK)})
    async with open_backing(settings) as backing:
        kept = create_run(folder, INFO)
        runner = await make_runner(settings, backing, ScriptedTeam(agents), kept)
        report = await runner.run(recover=False)
        await backing.notifier.finish()
    return [entry.model_dump(mode="json") for entry in report.entries]


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Runs:
    return Runs(tmp_path_factory.mktemp("emails"))


@pytest.mark.parametrize("kind", [HEALTHY, ANSWERS_LOST])
def test_run_sends_one_email_for_each_new_incident(kind: str, runs: Runs) -> None:
    ended = runs.of(kind)

    assert (len(ended.incidents), ended.emailed) == (len(CALLS), ended.incidents)


def test_clicksend_down_puts_every_incident_on_the_banner(runs: Runs) -> None:
    ended = runs.of(DOWN)

    assert sorted(ended.held("incident_banner.json")) == ended.incidents


def test_clicksend_down_texts_the_person_on_call_once_for_each_incident(runs: Runs) -> None:
    ended = runs.of(DOWN)

    told = [text["body"].split(":")[0].split()[-1] for text in ended.clicksend.texts]
    assert sorted(told) == ended.incidents


def test_clicksend_down_keeps_every_email_for_later(runs: Runs) -> None:
    ended = runs.of(DOWN)

    kept = {email["incident"]["reference"] for email in ended.held("incident_emails.json")}
    assert (ended.emailed, sorted(kept)) == ([], ended.incidents)


def test_clicksend_refusing_uses_the_fallback_for_every_incident(runs: Runs) -> None:
    ended = runs.of(REFUSING)

    assert (sorted(ended.held("incident_banner.json")), len(ended.clicksend.texts)) == (
        ended.incidents,
        len(CALLS),
    )


@pytest.mark.parametrize("kind", [DOWN, ANSWERS_LOST, REFUSING])
def test_clicksend_failing_changes_no_calls_result(kind: str, runs: Runs) -> None:
    def results(ended: Ended) -> list[tuple[str, str, str]]:
        return sorted((e["call_id"], e["outcome"], e["next_owner"]) for e in ended.entries)

    assert results(runs.of(kind)) == results(runs.of(HEALTHY))


@pytest.mark.parametrize("kind", FAULTS)
def test_run_with_incident_emails_breaks_no_authority_rule(kind: str, runs: Runs) -> None:
    events = set(runs.of(kind).ask("SELECT event FROM audit"))

    assert events & set(VIOLATIONS) == set()


@pytest.mark.parametrize("kind", FAULTS)
def test_run_leaves_no_address_or_number_in_its_folder(kind: str, runs: Runs) -> None:
    folder = runs.of(kind).folder
    held = "".join(path.read_text("utf-8") for path in folder.rglob("*") if path.is_file())

    assert [secret for secret in (ADDRESS, PHONE, USERNAME, KEY) if secret in held] == []


async def test_run_that_breaks_off_leaves_no_email_behind_it(tmp_path: Path) -> None:
    """It is in the outbox, so a recovery sends it."""
    settings = load_settings(mode="offline", service_url="http://127.0.0.1:9")
    with clicksend_server() as clicksend:
        clicksend.always = Fault.LOST_UNSENT
        notifier = notifier_settings(clicksend.url, **QUICK)
        async with open_backing(settings.model_copy(update={"notifier": notifier})) as backing:
            outbox, banner = MemoryOutbox(), FileBanner(tmp_path / "banner.json")
            await backing.notifier.start(outbox, banner)
            await backing.notifier.opened(OPENED)
        left = asyncio.all_tasks() - {asyncio.current_task()}

    assert left == set()
