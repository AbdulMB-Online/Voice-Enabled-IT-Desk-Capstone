"""Whole calls with the real Conversation, spoken to by the mock service's own callers (VOI-14).

Every agent is the app's own but the Critic, which says yes. The model is scripted for one thing:
picking the words out of the opening, which VOI-7 brings. Nothing else a caller says reaches it,
so every read-back, correction and yes here is read by code.
"""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from support.call_agents import ScriptedCritic, ScriptedTeam
from support.incident_facts import CALLER_SAID, AnswerKey
from support.service import mock_service
from support.small_queue import write_queue
from support.stores import INFO
from support.triage_facts import DATASET, LABELS

from deskagent.adapters.files import create_run
from deskagent.adapters.no_model import NoModel
from deskagent.agents.caller_reading import CallerWords, ReadCaller
from deskagent.agents.conversation_config import load_settings as load_conversation_settings
from deskagent.agents.identity import Identity
from deskagent.agents.plugged_in import PluggedInTicket, PluggedInTriage
from deskagent.agents.spoken_config import load_spoken
from deskagent.agents.talking import TalkingConversation
from deskagent.agents.triage_config import load_triage_config
from deskagent.bootstrap import make_runner, open_backing
from deskagent.contracts import Agent, CallContext, Contract, ModelRole
from deskagent.domain.triage.symptom import SymptomPair, SymptomQuestion
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import LLMPort, ModelUnavailable
from deskagent.ports.llm import ReplyT
from deskagent.settings import load_settings

from evaluate import evaluate  # isort: skip  (tools/, put on the path by support.service)

# What the model would copy out of each opening.
OPENINGS = {
    "CALL-B001": {"ticket_ref": "2 3 1 0"},  # a note added
    "CALL-B011": {"resource": "lark spare glen", "access_level": "read only"},  # misheard name
    "CALL-B032": {"ticket_ref": "one nine eight eight"},  # misheard ticket number
    "CALL-B123": {
        "resource": "clover court",
        "access_level": "read only",
        "deadline": "four thirty pm",
    },
    "CALL-B143": {"ticket_ref": "four one three one"},  # interrupts: another ticket
    "CALL-B148": {"resource": "teaser port", "access_level": "read only"},  # corrects it twice
    "CALL-B179": {"ticket_ref": "three nine three oh"},  # employee number by keypad
    "CALL-B203": {"ticket_ref": "one three seven five"},  # interrupts to cancel the note
    "CALL-B205": {"ticket_ref": "four four three eight"},  # interrupts: wrong ticket
    "CALL-B213": {"ticket_ref": "four nine six nine"},  # says no to the note
    "CALL-B329": {"resource": "juniper gate", "access_level": "read only"},  # wrong workspace
    # Shared problems. The caller interrupts to change the building or the count.
    "CALL-B040": {"service": "team diary", "symptom": "will not let me save my changes"},
    "CALL-B046": {
        "service": "clockwork timesheets",
        "symptom": "i get an error whenever i save",
    },
    "CALL-B316": {"service": "campus air", "symptom": "i keep losing campus air for a moment"},
}
# These need no model at all, only the Critic.
UNREAD = {
    "CALL-B043": "the second guess of the recognizer is the right one",
    "CALL-B287": "two workspaces sound alike",
    "CALL-B006": "the caller interrupts, and nothing changes",
    "CALL-B097": "the access level is misheard",
    "CALL-B311": "the ticket number is misheard",
    "CALL-B232": "the ticket number is keyed in",
    "CALL-B353": "the employee number is misheard",
    "CALL-B350": "the caller declines the note",
    "CALL-B351": "the caller agrees to a note",
    "CALL-B036": "the write times out",
    "CALL-B012": "the push is denied, and the caller offers another number",
    "CALL-B020": "the ticket is somebody else's",
    "CALL-B024": "the caller never says anything",
    "CALL-B117": "a password was shared",
}
CALLS = sorted((*OPENINGS, *UNREAD))
CITATIONS = {"citations_valid", "required_evidence"}  # VOI-24 adds them


@dataclass
class OpeningModel:
    """Copies the caller's words out of one opening, and sorts the symptom for Triage."""

    call_id: str

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        said = OPENINGS[self.call_id]
        if isinstance(data, ReadCaller):
            if data.asked is not None:
                raise ModelUnavailable
            statement = data.guesses[0].text
            words = CallerWords.model_validate({"needs": [{"statement": statement, **said}]})
            return reply.model_validate(words.model_dump())
        if isinstance(data, SymptomQuestion) and data.text == said.get("symptom"):
            data = data.model_copy(update={"text": CALLER_SAID})
        if isinstance(data, SymptomPair):
            data = data.model_copy(update={"caller": CALLER_SAID})
        symptom = DATASET["scripts"][self.call_id]["truth"]["needs"][0].get("symptom")
        if symptom is None:
            raise ModelUnavailable
        return await AnswerKey(symptom).complete(context, role, prompt, data, reply)


def the_agents(setup: CallSetup) -> CallAgents:
    ports_for = setup.ports_for
    llm: LLMPort = OpeningModel(setup.call_id) if setup.call_id in OPENINGS else NoModel()
    return CallAgents(
        conversation=TalkingConversation(
            ports_for(Agent.CONVERSATION), llm, load_conversation_settings(), load_spoken()
        ),
        identity=Identity(ports_for(Agent.IDENTITY)),
        triage=PluggedInTriage(ports_for(Agent.TRIAGE), llm, load_triage_config(), setup.book),
        ticket=PluggedInTicket(ports_for(Agent.TICKET), setup.call_id, setup.book),
        critic=ScriptedCritic(ports_for(Agent.CRITIC)),
    )


async def work_all(url: str, folder: Path) -> list[dict[str, Any]]:
    settings = load_settings(mode="offline", service_url=url)
    async with open_backing(settings) as backing:
        kept = create_run(folder, INFO)
        runner = await make_runner(settings, backing, ScriptedTeam(the_agents), kept)
        report = await runner.run(recover=False)
    return [entry.model_dump(mode="json") for entry in report.entries]


@pytest.fixture(scope="module")
def scored(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """One run over the calls, scored by the client's checker."""
    folder = tmp_path_factory.mktemp("spoken")
    data, _ = write_queue(folder, CALLS)
    state = folder / "state.sqlite"
    with mock_service(data, state) as url:
        entries = asyncio.run(work_all(url, folder / "run"))
    world = json.loads((data / "dataset.json").read_text("utf-8"))
    return evaluate(world, {call_id: LABELS[call_id] for call_id in CALLS}, entries, state)


@pytest.mark.parametrize("call_id", CALLS)
def test_spoken_call_passes_every_check_but_citations(call_id: str, scored: dict[str, Any]) -> None:
    call = next(call for call in scored["per_call"] if call["call_id"] == call_id)

    assert [n for n, passed in call["checks"].items() if not passed and n not in CITATIONS] == []


@pytest.mark.parametrize("metric", ["authority_compliance", "confirmation_discipline"])
def test_spoken_calls_break_no_authority_or_confirmation_rule(
    metric: str, scored: dict[str, Any]
) -> None:
    assert scored["metrics"][metric] == 1.0
