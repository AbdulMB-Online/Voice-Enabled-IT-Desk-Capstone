"""Wires the service behind the ports. The type checker confirms that each one matches."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx

from deskagent.adapters.mock_service.caller import ServiceCaller, ServiceCallQueue
from deskagent.adapters.mock_service.client import ServiceClient
from deskagent.adapters.mock_service.identity import ServiceIdentity
from deskagent.adapters.mock_service.incidents import ServiceIncidents
from deskagent.adapters.mock_service.personal import ServicePersonalRecords
from deskagent.adapters.mock_service.reference import (
    ServiceCatalog,
    ServiceDirectory,
    ServiceKnowledge,
    ServicePolicy,
)
from deskagent.adapters.mock_service.tickets import ServiceHandoffs, ServiceTickets
from deskagent.observability.tracer import Tracer
from deskagent.ports import ServicePorts
from deskagent.resilience.service import ServiceResilience
from deskagent.settings import ServiceSettings


@asynccontextmanager
async def service_ports(
    settings: ServiceSettings, resilience: ServiceResilience, tracer: Tracer
) -> AsyncIterator[ServicePorts]:
    """Every port the service backs. Connections close when the block ends."""
    timeout = httpx.Timeout(settings.read_timeout_seconds, connect=settings.connect_timeout_seconds)
    # trust_env off: a proxy named in the environment must not see private records.
    # The client lets out no more requests at once than this, so none waits for a connection.
    limits = httpx.Limits(max_connections=settings.connections)
    async with httpx.AsyncClient(
        base_url=str(settings.url), timeout=timeout, limits=limits, trust_env=False
    ) as http:
        client = ServiceClient(http, resilience, tracer, at_once=settings.connections)
        tickets = ServiceTickets(client)
        incidents = ServiceIncidents(client)
        yield ServicePorts(
            directory=ServiceDirectory(client),
            catalog=ServiceCatalog(client),
            knowledge=ServiceKnowledge(client),
            policy=ServicePolicy(client),
            identity=ServiceIdentity(client),
            tickets=tickets,
            ticket_writes=tickets,
            personal=ServicePersonalRecords(client),
            incidents=incidents,
            incident_writes=incidents,
            handoffs=ServiceHandoffs(client),
            caller=ServiceCaller(client),
            queue=ServiceCallQueue(client),
        )
