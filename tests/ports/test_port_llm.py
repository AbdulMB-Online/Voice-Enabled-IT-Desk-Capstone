from collections.abc import AsyncIterator

import pytest
from support.llm import HARNESSES, Judgement, LLMHarness

from deskagent.contracts import Agent, CallContext, CallId, Contract, ModelRole
from deskagent.ports import ModelRefused, ModelUnavailable, PortError, ReplyDidNotFit

CTX = CallContext(call_id=CallId("CALL-APP"), client=Agent.CRITIC)


class Question(Contract):
    about: str


@pytest.fixture(params=HARNESSES)
async def llm(request: pytest.FixtureRequest) -> AsyncIterator[LLMHarness]:
    async with HARNESSES[request.param]() as harness:
        yield harness


async def ask(llm: LLMHarness) -> Judgement:
    return await llm.port.complete(
        CTX, ModelRole.CRITIC, "review", Question(about="a write"), Judgement
    )


async def test_complete_returns_the_reply_in_the_shape_asked_for(llm: LLMHarness) -> None:
    llm.will_reply(ModelRole.CRITIC, "review", Judgement(approved=False))

    reply = await ask(llm)

    assert reply == Judgement(approved=False)


@pytest.mark.parametrize("error", [ModelUnavailable, ModelRefused, ReplyDidNotFit])
async def test_complete_raises_when_no_model_gives_a_usable_reply(
    llm: LLMHarness, error: type[PortError]
) -> None:
    llm.will_fail(ModelRole.CRITIC, "review", Judgement, error())

    with pytest.raises(error):
        await ask(llm)
