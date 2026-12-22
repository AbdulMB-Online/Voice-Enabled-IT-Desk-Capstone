"""The service records which agent asked, for every request that carries a call."""

import pytest
from support.harness import Harness, context
from support.world import ANA

from deskagent.contracts import Agent, EmployeeId


@pytest.mark.parametrize("client", [Agent.TRIAGE, Agent.CRITIC])
async def test_read_is_attributed_to_the_agent_that_made_it(
    harness: Harness, client: Agent
) -> None:
    await harness.start("CALL-APP")

    await harness.ports.tickets.tickets_for(context("CALL-APP", client), EmployeeId(ANA))

    assert client.value in harness.clients("CALL-APP")
