"""Recording a call's fault and comparing it with other calls' (VOI-25)."""

from datetime import datetime, timedelta

import pytest
from support.call_agents import detail, the_facts

from deskagent.adapters.memory import MemoryPossibleIncidents, MemoryStores
from deskagent.contracts import (
    CallId,
    CallInfo,
    CaseType,
    IncidentSignal,
    Outcome,
    RedactedText,
    ServiceId,
    SiteId,
)
from deskagent.domain.call.report import NeedResult
from deskagent.orchestration.signals import CallSignals

START = datetime(2026, 9, 3, 9, 0)
FACTS = the_facts(
    {"service": detail("SVC-1"), "symptom": detail("files will not save", "heard")},
    location=detail({"site_id": "SITE-1"}),
)
RESULTS = [(1, NeedResult(Outcome.RESOLVED_SELF_HELP, CaseType.INCIDENT))]


class Sorts:
    def __init__(self, code: str | None = "save_failure", error: Exception | None = None) -> None:
        self._code, self._error = code, error

    async def code(self, call_id: CallId, symptom: RedactedText) -> str | None:
        if self._error is not None:
            raise self._error
        return self._code


class Desk:
    def __init__(
        self, sorter: Sorts | None = None, listed: MemoryPossibleIncidents | None = None
    ) -> None:
        self.stores = MemoryStores()
        ports = self.stores.ports()
        self.listed = listed or MemoryPossibleIncidents()
        self.signals = CallSignals(
            sorter=sorter or Sorts(),
            reader=ports.records,
            writer=ports.record_writes,
            found=self.listed,
            window=timedelta(hours=4),
            minimum=2,
        )

    async def note(self, call_id: str, hours: float = 0) -> None:
        info = CallInfo(
            call_id=CallId(call_id), started_at=START + timedelta(hours=hours), channel="phone"
        )
        await self.signals.note(info, FACTS, RESULTS)

    def groups(self) -> list[list[str]]:
        return [[call.call_id for call in group.calls] for group in self.listed.all()]


async def test_note_two_calls_about_one_fault_are_listed() -> None:
    desk = Desk()

    await desk.note("CALL-1")
    await desk.note("CALL-2", hours=1)

    assert desk.groups() == [["CALL-1", "CALL-2"]]


async def test_note_an_earlier_call_that_finishes_later_is_still_grouped() -> None:
    desk = Desk()

    await desk.note("CALL-2", hours=1)
    await desk.note("CALL-1")

    assert desk.groups() == [["CALL-1", "CALL-2"]]


async def test_note_without_a_symptom_code_records_no_signal() -> None:
    desk = Desk(Sorts(code=None))

    await desk.note("CALL-1")
    await desk.note("CALL-2")

    assert desk.groups() == []


async def test_note_a_call_that_never_got_facts_records_nothing() -> None:
    desk = Desk()

    await desk.signals.note(
        CallInfo(call_id=CallId("CALL-1"), started_at=START, channel="phone"), None, []
    )

    assert desk.groups() == []


@pytest.mark.parametrize("broken", ["sorter", "store"])
async def test_note_that_fails_raises_nothing(broken: str) -> None:
    desk = Desk(Sorts(error=RuntimeError()) if broken == "sorter" else None)
    if broken == "store":
        desk.stores.go_down()

    await desk.note("CALL-1")

    assert desk.groups() == []


async def test_refresh_compares_again_what_was_added_to_the_store_later() -> None:
    desk = Desk()
    await desk.note("CALL-1")
    desk.stores.go_down()
    await desk.note("CALL-2")
    desk.stores.come_back()
    await desk.stores.ports().record_writes.add_signal(
        IncidentSignal(
            call_id=CallId("CALL-2"),
            started_at=START,
            service_id=ServiceId("SVC-1"),
            site_id=SiteId("SITE-1"),
            symptom_code="save_failure",
            affected_count=1,
        )
    )

    await desk.signals.refresh()

    assert desk.groups() == [["CALL-1", "CALL-2"]]


async def test_refresh_with_the_store_down_raises_nothing() -> None:
    desk = Desk()
    await desk.note("CALL-1")
    desk.stores.go_down()

    await desk.signals.refresh()

    assert desk.groups() == []


async def test_note_after_a_restart_keeps_the_calls_already_listed() -> None:
    before = Desk()
    await before.note("CALL-1")
    await before.note("CALL-2", hours=1)
    after = Desk(listed=before.listed)  # an empty store, as after a crash without a database

    await after.note("CALL-3", hours=2)

    assert after.groups() == [["CALL-1", "CALL-2", "CALL-3"]]


async def test_note_two_needs_about_one_fault_count_as_one_signal_with_the_most_of_both() -> None:
    need = {"service": detail("SVC-1"), "symptom": detail("files will not save", "heard")}
    two = the_facts(need, {**need, "scope": detail(5)}, location=detail({"site_id": "SITE-1"}))
    linked = NeedResult(Outcome.LINK_INCIDENT, CaseType.INCIDENT, reference="INC-1")
    handed_off = NeedResult(Outcome.SECURE_HANDOFF, CaseType.INCIDENT)
    desk = Desk()
    info = CallInfo(call_id=CallId("CALL-1"), started_at=START, channel="phone")

    await desk.signals.note(info, two, [(2, linked), (1, handed_off)])
    await desk.note("CALL-2")

    first = desk.listed.all()[0].calls[0]
    assert (first.affected_count, first.reference) == (5, "INC-1")
