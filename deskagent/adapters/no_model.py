"""What stands in for a model until VOI-7 adds one. Every request fails, so nothing is guessed."""

from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.ports import ModelUnavailable
from deskagent.ports.llm import ReplyT


class NoModel:
    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        raise ModelUnavailable
