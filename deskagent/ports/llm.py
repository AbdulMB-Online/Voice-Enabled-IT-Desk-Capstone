"""Model calls. An agent names a role and a prompt, and never holds prompt text."""

from typing import Protocol, TypeVar

from deskagent.contracts import CallContext, Contract, ModelRole

ReplyT = TypeVar("ReplyT", bound=Contract)


class LLMPort(Protocol):
    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        """Fills the named prompt with data and returns a reply of the given shape.

        Caller text belongs in data only after the secret filter. A SecretStr field reaches
        the model as asterisks.
        """
        ...
