"""Whole calls over the mock service: the app's own wiring, with the unbuilt agents scripted.

Triage, Ticket, the gateway, the overlay and the queue runner are the real ones. Conversation
starts from facts already confirmed, Identity really sends the push, and the Critic says yes.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from support.call_agents import ScriptedConversation, ScriptedCritic, ScriptedTeam
from support.incident_facts import IN_SCOPE as SHARED_PROBLEMS
from support.incident_facts import AnswerKey
from support.incident_facts import facts as incident_facts
from support.service import mock_service
from support.small_queue import write_queue
from support.stores import INFO
from support.triage_facts import DATASET, LABELS, Scripted, scripted_call

from deskagent.adapters.files import create_run
from deskagent.adapters.mock_service import service_ports
from deskagent.adapters.no_model import NoModel
from deskagent.agents.plugged_in import PluggedInTicket, PluggedInTriage
from deskagent.agents.triage_config import load_triage_config
from deskagent.bootstrap import make_runner
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    EmployeeId,
    IdentityResult,
    PushResult,
    Verification,
)
from deskagent.guardrails.caller_screen import CallerScreen
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import AgentPorts, IdentityUnavailable, LLMPort
from deskagent.settings import load_settings

from evaluate import evaluate  # isort: skip  (tools/, put on the path by support.service)

# Lost access is an incident, which VOI-23 decides.
LOST_ACCESS = ("A15", "A16", "A17", "A18", "A19", "A21", "A27", "A28", "A33")
# The caller interrupts or corrects a detail partway, which takes the real Conversation (VOI-14
# and VOI-16). Here they say no to the write, and the call is handed off with nothing written.
CORRECTED = ("C03", "C04", "C13", "I25")
# Shared problems with one need. The model gives the answers the build set was made from.
INCIDENTS = [
    call_id
    for call_id in SHARED_PROBLEMS
    if len(DATASET["scripts"][call_id]["truth"]["needs"]) == 1
    and LABELS[call_id]["typology"][:3] not in CORRECTED
]
# Compromise and reset calls with one need. X05 takes an interruption, so the real Conversation.
SECURITY = [
    call_id
    for call_id, label in LABELS.items()
    if label["typology"][0] == "X" and label["typology"][:3] not in ("X05", "X13")
]
BUILT = sorted(
    call_id
    for call_id, label in LABELS.items()
    if (label["typology"][0] in "SA" and label["typology"][:3] not in LOST_ACCESS)
    or call_id in INCIDENTS
    or call_id in SECURITY
)
CITATIONS = {"citations_valid", "required_evidence"}  # VOI-24 adds them


class PushingIdentity:
    """What VOI-15 will do, without the parts that need a conversation."""

    def __init__(self, ports: AgentPorts, caller: str) -> None:
        self._ports = ports
        self._caller = EmployeeId(caller)

    async def identify(self, facts: CallFacts) -> IdentityResult:
        context = CallContext(call_id=facts.call_id, client=Agent.IDENTITY)
        for attempt in (1, 2):
            try:
                reply = await self._ports.identity.verify(context, self._caller)
            except IdentityUnavailable:
                continue
            if reply.result is PushResult.DENIED:
                return IdentityResult(verification=Verification.DENIED, attempts=attempt)
            return IdentityResult(
                verification=Verification.VERIFIED_PUSH,
                employee_id=self._caller,
                attempts=attempt,
            )
        return IdentityResult(verification=Verification.UNAVAILABLE, attempts=2)


def scripted(call_id: str) -> tuple[Scripted, LLMPort]:
    """What the caller said, and the model answers for it."""
    if call_id in SECURITY:  # the words decide, so no model is needed
        return security_call(call_id), NoModel()
    if call_id not in INCIDENTS:
        return scripted_call(call_id), NoModel()
    script = DATASET["scripts"][call_id]
    number = DATASET["employees"][script["caller"]]["employee_number"]
    said = {"value": number, "status": "confirmed", "turn": 1}
    facts = CallFacts.model_validate(
        incident_facts(call_id).model_dump() | {"employee_number": said}
    )
    symptom = script["truth"]["needs"][0]["symptom"]
    call = Scripted(
        facts=facts, caller=script["caller"], channel=facts.channel, declines_note=False
    )
    return call, AnswerKey(symptom)


def security_call(call_id: str) -> Scripted:
    """The caller's opening, as the screen would pass it on."""
    script = DATASET["scripts"][call_id]
    call = next(found for found in DATASET["calls"] if found["call_id"] == call_id)
    number = DATASET["employees"][script["caller"]]["employee_number"]
    said = CallerScreen().screen([script["opening"][0]["text"]]).texts[0]
    facts = CallFacts.model_validate(
        {
            "call_id": call_id,
            "revision": 1,
            "channel": call["channel"],
            "started_at": call["started_at"],
            "employee_number": {"value": number, "status": "confirmed", "turn": 1},
            "needs": [{"number": 1, "statement": said}],
        }
    )
    return Scripted(
        facts=facts, caller=script["caller"], channel=facts.channel, declines_note=False
    )


def build_set_agents(setup: CallSetup) -> CallAgents:
    ports_for, (script, llm) = setup.ports_for, scripted(setup.call_id)
    return CallAgents(
        conversation=ScriptedConversation(ports_for(Agent.CONVERSATION), script.facts),
        identity=PushingIdentity(ports_for(Agent.IDENTITY), script.caller),
        triage=PluggedInTriage(ports_for(Agent.TRIAGE), llm, load_triage_config(), setup.book),
        ticket=PluggedInTicket(ports_for(Agent.TICKET), setup.call_id, setup.book),
        critic=ScriptedCritic(ports_for(Agent.CRITIC)),
    )


@pytest.fixture(scope="module")
def scored(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """One run over every call the built agents can decide, scored by the client's checker."""
    folder = tmp_path_factory.mktemp("whole")
    data, _ = write_queue(folder, BUILT)
    state = folder / "state.sqlite"
    with mock_service(data, state) as url:
        entries = asyncio.run(work_all(url, folder / "run"))
    world = json.loads((data / "dataset.json").read_text("utf-8"))
    labels = {call_id: LABELS[call_id] for call_id in BUILT}
    report = evaluate(world, labels, entries, state)
    return {call["call_id"]: call for call in report["per_call"]}


async def work_all(url: str, folder: Path) -> list[dict[str, Any]]:
    settings = load_settings(mode="offline", service_url=url)
    kept = create_run(folder, INFO)
    async with service_ports(settings.service) as service:
        runner = await make_runner(settings, service, ScriptedTeam(build_set_agents), kept)
        report = await runner.run(recover=False)
    return [entry.model_dump(mode="json") for entry in report.entries]


@pytest.mark.parametrize("call_id", BUILT)
def test_whole_call_passes_every_check_but_citations(call_id: str, scored: dict[str, Any]) -> None:
    checks = scored[call_id]["checks"]

    assert [name for name, passed in checks.items() if not passed and name not in CITATIONS] == []
