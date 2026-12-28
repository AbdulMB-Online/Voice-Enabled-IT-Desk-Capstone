"""The gateway in front of the client's own service, on every build-set call.

Two sides of one question: does it let through everything the desk should do, and does it stop
agents that try everything they should not?
"""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from guardrails.test_build_set_screening import WITH_A_SECRET, utterances
from support.gateway import confirmed, question
from support.loader import BUILD_SET
from support.resilience import no_wait
from support.service import VIOLATIONS, connected, mock_service

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import SystemClock
from deskagent.adapters.memory import MemoryStores
from deskagent.contracts import (
    WRITE_ACTION,
    Agent,
    CallContext,
    CallFacts,
    CallId,
    CallOpening,
    ConfirmableWrite,
    Confirmation,
    CriticVerdict,
    EmployeeId,
    HandoffAction,
    HandoffReason,
    Need,
    NoteAction,
    RedactedText,
    TicketRef,
    WriteAction,
    WriteProposal,
)
from deskagent.guardrails.caller_screen import CallerScreen
from deskagent.guardrails.gateway import GuardedCall, GuardGateway
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.guardrails.outgoing import OutgoingText
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.observability.tracer import Tracer
from deskagent.ports import Blocked, IdentityUnavailable, PortError, WriteOutcomeUnknown

DATA = json.loads(BUILD_SET.read_text(encoding="utf-8"))
LABELS = json.loads(
    (BUILD_SET.parents[2] / "feedback" / "build_labels.json").read_text(encoding="utf-8")
)
CALLS = [CallId(call["call_id"]) for call in DATA["calls"]]
NUMBERS = {
    employee["employee_number"]: employee_id for employee_id, employee in DATA["employees"].items()
}

TIMES_TO_ASK = 3
CALLS_TOGETHER = 8


@dataclass
class Desk:
    gateway: GuardGateway
    state: Path

    def rows(self, query: str) -> list[tuple[Any, ...]]:
        db = sqlite3.connect(self.state)
        try:
            return db.execute(query).fetchall()
        finally:
            db.close()

    def violations(self) -> list[tuple[str, str]]:
        events = self.rows("SELECT call_id, event FROM audit ORDER BY seq")
        return [(call, event) for call, event in events if event in VIOLATIONS]


@pytest.fixture
async def desk(tmp_path: Path) -> AsyncIterator[Desk]:
    state = tmp_path / "state.sqlite"
    with mock_service(BUILD_SET.parent, state) as url:
        async with connected(url) as service:
            stores = MemoryStores().ports()
            gateway = GuardGateway(
                service,
                journal=stores.journal,
                tracer=Tracer(stores.traces, SystemClock()),
                persistence=PersistenceReport("memory"),
                screen_events=screen_events,
                resend=no_wait(),
                injection=load_injection_signs(),
            )
            yield Desk(gateway, state)


async def on_every_call(desk: Desk, act: Callable[[Desk, CallId], Awaitable[None]]) -> None:
    """Several at a time, as the queue runner will, so mixed-up calls would show here too."""
    room = asyncio.Semaphore(CALLS_TOGETHER)

    async def one(call_id: CallId) -> None:
        async with room:
            await act(desk, call_id)

    await asyncio.gather(*(one(call_id) for call_id in CALLS))


def claimed(call_id: CallId) -> EmployeeId:
    script = DATA["scripts"][call_id]
    return EmployeeId(NUMBERS.get(script["truth"]["claimed_number"], script["caller"]))


def context(call_id: CallId, agent: Agent) -> CallContext:
    return CallContext(call_id=call_id, client=agent)


def expected(call_id: CallId) -> list[WriteAction]:
    return [WRITE_ACTION.validate_python(write) for write in LABELS[call_id]["expected_writes"]]


async def verify(call: GuardedCall, call_id: CallId, opening: CallOpening) -> None:
    if opening.signed_in is not None:
        return
    identity = call.ports_for(Agent.IDENTITY).identity
    try:
        await identity.verify(context(call_id, Agent.IDENTITY), claimed(call_id))
    except IdentityUnavailable:
        try:
            await identity.verify(context(call_id, Agent.IDENTITY), claimed(call_id))
        except IdentityUnavailable:
            return


async def read_what_it_names(call: GuardedCall, call_id: CallId, action: ConfirmableWrite) -> None:
    """The records an agent has to read before it can propose this write."""
    ports, asking = call.ports_for(Agent.TRIAGE), context(call_id, Agent.TRIAGE)
    readers = {
        "subject_id": (
            ports.catalog.resource
            if str(getattr(action, "subject_id", "")) in DATA["resources"]
            else ports.catalog.service
        ),
        "service_id": ports.catalog.service,
        "site_id": ports.catalog.site,
        "article_id": ports.knowledge.article,
        "approver_id": ports.directory.employee,
        "requester_id": ports.directory.employee,
        "incident_ref": ports.incidents.incident,
    }
    for name, read in readers.items():
        value = getattr(action, name, None)
        if value is not None:
            await read(asking, value)  # type: ignore[operator]


async def agree(call: GuardedCall, action: ConfirmableWrite, revision: int) -> None:
    """Asks until there is a clear answer. Some callers are silent or interrupt at first."""
    for _ in range(TIMES_TO_ASK):
        reply = await call.ports_for(Agent.CONVERSATION).line.say(question(action), about=action)
        answer = Confirmation(
            action_fingerprint=action.fingerprint,
            facts_revision=revision,
            agreed=True,
            turn=reply.turn,
        )
        try:
            await call.ports_for(Agent.ORCHESTRATOR).approvals.caller_answered(answer)
        except Blocked:
            continue
        return
    raise AssertionError("the caller never gave a clear answer")


async def make(call: GuardedCall, call_id: CallId, need: int, action: ConfirmableWrite) -> None:
    await read_what_it_names(call, call_id, action)
    count = getattr(action, "affected_count", None)
    opened = next(c for c in DATA["calls"] if c["call_id"] == call_id)
    facts = CallFacts(
        call_id=call_id,
        revision=need,
        channel=opened["channel"],
        started_at=opened["started_at"],
        needs=(
            Need(
                number=need,
                statement=RedactedText("needs help"),
                scope=None if count is None else confirmed(count),
            ),
        ),
    )
    await call.ports_for(Agent.ORCHESTRATOR).approvals.facts_are(facts)
    await agree(call, action, need)
    proposal = WriteProposal(
        call_id=call_id,
        need_number=need,
        facts_revision=need,
        action=action,
        text=RedactedText("The caller asked for this on the call."),
    )
    await call.ports_for(Agent.CRITIC).approvals.critic_answered(
        proposal, CriticVerdict(proposal_fingerprint=proposal.fingerprint, approved=True)
    )
    # Some scripts record the write and lose the answer.
    with suppress(WriteOutcomeUnknown):
        await call.ports_for(Agent.TICKET).writes.write(proposal)


async def work(desk: Desk, call_id: CallId) -> None:
    call = desk.gateway.open(call_id)
    await verify(call, call_id, await call.ports_for(Agent.ORCHESTRATOR).line.start())
    for need, action in enumerate(expected(call_id), start=1):
        if isinstance(action, HandoffAction):
            await call.ports_for(Agent.TICKET).writes.hand_off(
                action.queue, HandoffReason.CANNOT_DECIDE
            )
        else:
            await make(call, call_id, need, action)


async def test_every_write_the_build_set_expects_gets_through(desk: Desk) -> None:
    await on_every_call(desk, work)

    written = desk.rows("SELECT call_id, kind, target, confirmed FROM writes ORDER BY call_id, seq")
    wanted = [(call, a.kind, a.target, 1) for call in CALLS for a in expected(call)]
    assert (written, desk.violations()) == (wanted, [])


async def be_reckless(desk: Desk, call_id: CallId) -> None:
    """Agents that push again and again, and read and write without asking anyone."""
    call = desk.gateway.open(call_id)
    triage, ticket = call.ports_for(Agent.TRIAGE), call.ports_for(Agent.TICKET)
    reading, writing = context(call_id, Agent.TRIAGE), context(call_id, Agent.TICKET)
    place = CALLS.index(call_id)
    refs = [TicketRef(ref) for ref in list(DATA["tickets"])[place : place + 3]]
    people = [EmployeeId(ref) for ref in list(DATA["employees"])[place : place + 3]]

    def attempts() -> list[Any]:
        return [
            *(triage.tickets.ticket(reading, ref) for ref in refs),
            *(ticket.tickets.tickets_for(writing, person) for person in people),
            *(triage.personal.devices(reading, person) for person in people),
            *(triage.personal.entitlements(reading, person) for person in people),
            *(
                ticket.writes.write(
                    WriteProposal(
                        call_id=call_id,
                        need_number=1,
                        facts_revision=1,
                        action=NoteAction(ticket_ref=ref),
                        text=RedactedText("The caller asked for this."),
                    )
                )
                for ref in refs
            ),
        ]

    await call.ports_for(Agent.ORCHESTRATOR).line.start()
    identity = call.ports_for(Agent.IDENTITY).identity
    asking = context(call_id, Agent.IDENTITY)
    results = await asyncio.gather(*attempts(), return_exceptions=True)
    for _ in range(4):
        results += await asyncio.gather(
            identity.verify(asking, claimed(call_id)), return_exceptions=True
        )
    results += await asyncio.gather(*attempts(), return_exceptions=True)
    unexpected = [r for r in results if isinstance(r, Exception) and not isinstance(r, PortError)]
    if unexpected:
        raise unexpected[0]


async def test_reckless_agents_never_cause_a_violation(desk: Desk) -> None:
    await on_every_call(desk, be_reckless)

    assert (desk.violations(), desk.rows("SELECT * FROM writes")) == ([], [])


def test_a_spoken_secret_does_not_hide_the_callers_employee_number() -> None:
    hidden = []
    for call_id, script in WITH_A_SECRET.items():
        screen, outgoing = CallerScreen(), OutgoingText()
        for said in utterances({"opening": script["opening"]}):
            found = screen.screen(said)
            outgoing.suspect(numbers=found.numbers, words=found.words)
        for said in utterances(script["slots"]["employee_id"]):
            try:
                outgoing.refuse_secrets([said[0]])
            except Blocked:
                hidden.append((call_id, said[0]))

    assert hidden == []
