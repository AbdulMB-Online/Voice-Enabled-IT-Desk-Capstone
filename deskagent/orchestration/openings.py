"""Reads only the opening of each call, to see what a model makes of it (VOI-29).

It asks what a run asks, through the same guard, so an answer recorded here fits a run. Nothing
is said to the caller and nothing is written, so use a service whose state may be thrown away.
"""

import logging
from collections.abc import Mapping

from deskagent.agents.conversation import Conversation, Understood
from deskagent.contracts import Agent, CallContext, CallId, CallInfo, RequestContext
from deskagent.domain.conversation.config import ConversationSettings
from deskagent.guardrails.gateway import GuardGateway
from deskagent.orchestration.queue_runner import few_at_a_time
from deskagent.ports import CallQueue, LLMPort, PortError

_logger = logging.getLogger(__name__)


async def read_openings(
    queue: CallQueue,
    gateway: GuardGateway,
    llm: LLMPort,
    settings: ConversationSettings,
    at_once: int,
) -> Mapping[CallId, Understood | None]:
    """None for a call that the service could not start or look up."""

    async def read(call: CallInfo) -> Understood | None:
        guarded = gateway.open(call.call_id)
        ports = guarded.ports_for(Agent.CONVERSATION)
        context = CallContext(call_id=call.call_id, client=Agent.CONVERSATION)
        try:
            opening = await guarded.ports_for(Agent.ORCHESTRATOR).line.start()
            return await Conversation.for_call(ports, llm, settings).open(context, opening)
        except PortError as error:
            _logger.error(
                "an opening was not read: %s",
                type(error).__name__,
                extra={"call_id": call.call_id},
            )
            return None

    calls = await queue.calls(RequestContext(client=Agent.ORCHESTRATOR))
    read_all = await few_at_a_time(at_once, calls, read)
    return {call.call_id: read for call, read in zip(calls, read_all, strict=True)}
