"""The build set reads the same through the mock service as through the fake."""

import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from support.loader import BUILD_SET, load_build_set
from support.service import mock_service, service_settings

from deskagent.adapters.fake import FakeDesk, fake_ports
from deskagent.adapters.mock_service import service_ports
from deskagent.contracts import Agent, CallContext, CallId, IncidentFilter, RequestContext
from deskagent.ports import ServicePorts

DATA = json.loads(BUILD_SET.read_text(encoding="utf-8"))
CTX = RequestContext(client=Agent.TRIAGE)
LAST_CALL = max(DATA["calls"], key=lambda call: call["started_at"])["call_id"]


def in_call(call_id: str) -> CallContext:
    return CallContext(call_id=CallId(call_id), client=Agent.TRIAGE)


@pytest.fixture(scope="module")
def url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    state = tmp_path_factory.mktemp("build-set") / "state.sqlite"
    with mock_service(BUILD_SET.parent, Path(state)) as address:
        yield address


@pytest.fixture
async def service(url: str) -> AsyncIterator[ServicePorts]:
    async with service_ports(service_settings(url)) as ports:
        yield ports


@pytest.fixture
def desk() -> FakeDesk:
    return FakeDesk(load_build_set())


@pytest.mark.parametrize(
    ("port", "read", "records"),
    [
        ("catalog", "site", "sites"),
        ("catalog", "building", "buildings"),
        ("catalog", "component", "components"),
        ("catalog", "service", "services"),
        ("catalog", "resource", "resources"),
        ("directory", "employee", "employees"),
        ("knowledge", "articles", "services"),
        ("knowledge", "article", "articles"),
        ("policy", "policy", "policies"),
    ],
)
async def test_every_reference_record_reads_the_same(
    service: ServicePorts, desk: FakeDesk, port: str, read: str, records: str
) -> None:
    async def everything(ports: ServicePorts) -> list[Any]:
        reader = getattr(getattr(ports, port), read)
        return [await reader(CTX, key) for key in DATA[records]]

    assert await everything(service) == await everything(fake_ports(desk))


async def test_every_incident_reads_the_same(service: ServicePorts, desk: FakeDesk) -> None:
    async def everything(ports: ServicePorts) -> list[Any]:
        ctx = in_call(LAST_CALL)
        listed = await ports.incidents.incidents(ctx, IncidentFilter.ALL)
        return [await ports.incidents.incident(ctx, found.incident_ref) for found in listed]

    assert await everything(service) == await everything(fake_ports(desk))


async def test_every_call_sees_the_same_open_incidents(
    service: ServicePorts, desk: FakeDesk
) -> None:
    async def everything(ports: ServicePorts) -> list[Any]:
        return [await ports.incidents.incidents(in_call(call["call_id"])) for call in DATA["calls"]]

    assert await everything(service) == await everything(fake_ports(desk))


async def test_every_app_caller_reads_the_same_private_records(
    service: ServicePorts, desk: FakeDesk
) -> None:
    async def private(ports: ServicePorts, ctx: CallContext, caller: Any) -> tuple[Any, ...]:
        return (
            await ports.tickets.tickets_for(ctx, caller),
            await ports.personal.entitlements(ctx, caller),
            await ports.personal.devices(ctx, caller),
        )

    differences = []
    for call in await service.queue.calls(CTX):
        ctx = in_call(call.call_id)
        session = (await service.caller.start(ctx)).session
        if session is None:
            continue
        desk.set_caller(call.call_id, session.employee_id)
        desk.start_call(call.call_id)
        served = await private(service, ctx, session.employee_id)
        if served != await private(fake_ports(desk), ctx, session.employee_id):
            differences.append(call.call_id)

    assert differences == []
