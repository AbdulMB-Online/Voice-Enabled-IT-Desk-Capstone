"""A model that answers only what a test told it to expect, in order."""

from dataclasses import dataclass

from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.ports import PortError
from deskagent.ports.llm import ReplyT


class UnexpectedModelCall(AssertionError):
    """Not a PortError, so an agent's degraded path cannot swallow a test mistake."""


@dataclass(frozen=True)
class ExpectedCall:
    role: ModelRole
    prompt: str
    schema: type[Contract]
    outcome: Contract | PortError
    data: Contract | None = None


@dataclass(frozen=True)
class ModelCall:
    context: CallContext
    role: ModelRole
    prompt: str
    data: Contract


class ScriptedLLM:
    def __init__(self) -> None:
        self.unused: list[ExpectedCall] = []
        self.calls: list[ModelCall] = []

    def expect(
        self, role: ModelRole, prompt: str, reply: Contract, data: Contract | None = None
    ) -> None:
        self.unused.append(ExpectedCall(role, prompt, type(reply), reply, data))

    def expect_failure(
        self, role: ModelRole, prompt: str, schema: type[Contract], error: PortError
    ) -> None:
        self.unused.append(ExpectedCall(role, prompt, schema, error))

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        asked = f"{role.value}/{prompt} for {reply.__name__}"
        if not self.unused:
            raise UnexpectedModelCall(f"no model call was expected, got {asked}")
        expected = self.unused[0]
        if (role, prompt, reply) != (expected.role, expected.prompt, expected.schema):
            raise UnexpectedModelCall(
                f"expected {expected.role.value}/{expected.prompt} "
                f"for {expected.schema.__name__}, got {asked}"
            )
        if expected.data is not None and data != expected.data:
            raise UnexpectedModelCall(f"the data for {asked} is not what the test expected")
        self.unused.pop(0)
        self.calls.append(ModelCall(context, role, prompt, data))
        if isinstance(expected.outcome, PortError):
            raise expected.outcome
        # Its type is the schema checked above, so this only tells the type checker.
        return reply.model_validate(expected.outcome)
