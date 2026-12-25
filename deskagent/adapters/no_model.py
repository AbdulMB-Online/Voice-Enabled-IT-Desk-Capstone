"""A model that is always down, for tests of what the desk does without one."""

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
