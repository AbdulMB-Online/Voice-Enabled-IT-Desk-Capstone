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
from support.service import mock_service
from support.small_queue import write_queue
from support.stores import INFO
from support.triage_facts import LABELS, scripted_call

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
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import AgentPorts, IdentityUnavailable
from deskagent.settings import load_settings

from evaluate import evaluate  # isort: skip  (tools/, put on the path by support.service)

# Lost access is an incident, which VOI-23 decides.
LOST_ACCESS = ("A15", "A16", "A17", "A18", "A19", "A21", "A27", "A28", "A33")
BUILT = sorted(
    call_id
    for call_id, label in LABELS.items()
    if label["typology"][0] in "SA" and label["typology"][:3] not in LOST_ACCESS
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


def build_set_agents(setup: CallSetup) -> CallAgents:
    ports_for, scripted = setup.ports_for, scripted_call(setup.call_id)
    return CallAgents(
        conversation=ScriptedConversation(ports_for(Agent.CONVERSATION), scripted.facts),
        identity=PushingIdentity(ports_for(Agent.IDENTITY), scripted.caller),
        triage=PluggedInTriage(
            ports_for(Agent.TRIAGE), NoModel(), load_triage_config(), setup.book
        ),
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
