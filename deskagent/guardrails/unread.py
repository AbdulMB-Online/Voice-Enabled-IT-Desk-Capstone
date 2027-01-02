"""Traces the records an agent could not read, each once in a call."""

from deskagent.contracts import Agent, RequestContext, UnreadTrace
from deskagent.guardrails.call_guard import CallGuard


class AgentUnread:
    """Nothing is stopped here. It is beside the guards because only they hold the trace."""

    def __init__(self, guard: CallGuard, agent: Agent, told: set[UnreadTrace]) -> None:
        self._guard = guard
        self._agent = agent
        self._told = told  # shared by the call: an agent decides many times, on the same records

    async def unread(self, context: RequestContext, what: UnreadTrace) -> None:
        if what in self._told:
            return
        self._told.add(what)
        await self._guard.tracer.record(self._guard.context(self._agent, context), what)
