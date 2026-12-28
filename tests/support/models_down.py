"""Models that work for every role but one."""

from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.ports import LLMPort, ModelUnavailable
from deskagent.ports.llm import ReplyT


class Without:
    """Every model of `down` is unreachable. With None, nothing is."""

    def __init__(self, down: ModelRole | None, model: LLMPort) -> None:
        self._down = down
        self._model = model

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        if role is self._down:
            raise ModelUnavailable
        return await self._model.complete(context, role, prompt, data, reply)
