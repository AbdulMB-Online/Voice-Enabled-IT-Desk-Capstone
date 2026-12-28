"""Triage waits for this query while a caller is on the line, and several calls ask at once."""

import asyncio
import time
from statistics import quantiles

import pytest
from support.postgres import stores_for

from deskagent.adapters.memory.journal import MemoryJournal
from deskagent.adapters.memory.outage import Outage
from deskagent.contracts import Component, ServiceId
from deskagent.contracts.service_records import Service
from deskagent.settings import DatabaseSettings

pytestmark = pytest.mark.database

SERVICES, PARTS = 200, 2000  # far more than the build set has
CALLS, QUERIES_EACH = 4, 50
LIMIT_MS = 50


def part(number: int) -> Component:
    """Each relies on two further on, so every walk is deep and meets itself again."""
    return Component.model_validate(
        {
            "component_id": f"CMP-{number}",
            "name": f"Part {number}",
            "depends_on": [f"CMP-{n}" for n in (number * 2, number * 2 + 1) if n < PARTS],
            "sites": ["SITE-1"],
            "owner_group": "GRP-1",
        }
    )


def service(number: int) -> Service:
    return Service.model_validate(
        {
            "service_id": f"SVC-{number}",
            "name": f"Service {number}",
            "depends_on": [f"CMP-{number + 20}"],
            "owner_group": "GRP-1",
        }
    )


async def test_database_answers_what_a_service_relies_on_quickly(
    database: DatabaseSettings,
) -> None:
    async with stores_for(database) as opened:
        stores = opened.ports(MemoryJournal(Outage()))
        records = [part(n) for n in range(1, PARTS)] + [service(n) for n in range(SERVICES)]
        for start in range(0, len(records), 200):
            await stores.graph_writes.save(*records[start : start + 200])

        async def one_call(call: int) -> list[float]:
            took = []
            for query in range(QUERIES_EACH):
                began = time.perf_counter()
                await stores.graph.dependencies(ServiceId(f"SVC-{(call * 50 + query) % SERVICES}"))
                took.append((time.perf_counter() - began) * 1000)
            return took

        times = await asyncio.gather(*(one_call(call) for call in range(CALLS)))

    assert quantiles([ms for call in times for ms in call], n=20)[-1] < LIMIT_MS
