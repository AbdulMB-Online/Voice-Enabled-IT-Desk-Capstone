"""The gateway says when an incident is known to be recorded, and nothing more (VOI-17)."""

import pytest
from support.gateway import NOTE, STARTED, GuardedWorld

from deskagent.contracts import (
    Agent,
    ConfirmableWrite,
    IncidentAction,
    IncidentRef,
    JournalState,
    ReportAction,
    ServiceId,
    SiteId,
    WriteProposal,
)
from deskagent.ports import GuardedWrites, OpenedIncident, StoreUnavailable, WriteOutcomeUnknown

INCIDENT = IncidentAction(service_id=ServiceId("SVC-1"), site_id=SiteId("SITE-1"), affected_count=3)


class Told:
    """Keeps what it was told, and what the journal said at that moment."""

    def __init__(self, world: GuardedWorld, fails_with: Exception | None = None) -> None:
        self._world = world
        self._fails_with = fails_with
        self.incidents: list[OpenedIncident] = []
        self.journal: list[JournalState] = []

    async def opened(self, incident: OpenedIncident) -> None:
        self.incidents.append(incident)
        entries = await self._world.stores.journal.entries(self._world.call_id)
        self.journal += [entry.state for entry in entries]
        if self._fails_with is not None:
            raise self._fails_with


def writes(world: GuardedWorld) -> GuardedWrites:
    return world.ports(Agent.TICKET).writes


async def ready(
    action: ConfirmableWrite = INCIDENT,
    call: str = "CALL-APP",
    fails_with: Exception | None = None,
) -> tuple[Told, GuardedWorld, WriteProposal]:
    world = GuardedWorld(call)
    told = Told(world, fails_with)
    world.incidents = told
    world.connect()
    await world.started()
    triage, context = world.ports(Agent.TRIAGE), world.context(Agent.TRIAGE)
    await triage.catalog.sites(context)
    await triage.catalog.service(context, ServiceId("SVC-1"))
    await triage.incidents.incident(context, IncidentRef("INC-100"))
    return told, world, await world.approved(action)


async def test_a_recorded_incident_is_told_with_its_facts() -> None:
    told, world, proposal = await ready()

    receipt = await writes(world).write(proposal)

    assert told.incidents == [
        OpenedIncident(
            call_id=world.call_id,
            reference=IncidentRef(receipt.reference),
            service_id=INCIDENT.service_id,
            site_id=INCIDENT.site_id,
            affected_count=3,
            reported_at=STARTED,
        )
    ]


async def test_an_incident_is_told_before_the_journal_calls_it_done() -> None:
    """A crash in between leaves an email to send, never a finished write without one."""
    told, world, proposal = await ready()

    await writes(world).write(proposal)

    assert told.journal == [JournalState.PENDING]


async def test_a_listener_that_fails_does_not_fail_the_write() -> None:
    _, world, proposal = await ready(fails_with=StoreUnavailable())

    receipt = await writes(world).write(proposal)

    (entry,) = await world.stores.journal.entries(world.call_id)
    assert (entry.state, entry.reference) == (JournalState.COMMITTED, receipt.reference)


async def test_an_incident_whose_answer_was_lost_is_not_told() -> None:
    told, world, proposal = await ready(call="CALL-LOSTACK")

    with pytest.raises(WriteOutcomeUnknown):
        await writes(world).write(proposal)

    assert told.incidents == []


async def test_an_incident_found_after_its_answer_was_lost_is_told() -> None:
    told, world, proposal = await ready(call="CALL-LOSTACK")
    with pytest.raises(WriteOutcomeUnknown):
        await writes(world).write(proposal)

    await writes(world).found(proposal, "INC-9001")

    assert [incident.reference for incident in told.incidents] == ["INC-9001"]


@pytest.mark.parametrize(
    "action",
    [
        NOTE,
        ReportAction(incident_ref=IncidentRef("INC-100"), affected_count=3),
    ],
    ids=["note", "report"],
)
async def test_a_write_that_opens_no_incident_is_not_told(action: ConfirmableWrite) -> None:
    told, world, proposal = await ready(action)

    await writes(world).write(proposal)

    assert told.incidents == []
