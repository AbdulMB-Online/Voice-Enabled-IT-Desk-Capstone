"""When a chaos run breaks something: always, or now and then from a seed (VOI-26)."""

import pytest
from support.models_down import Without

from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.ports import ModelUnavailable
from deskagent.ports.llm import ReplyT
from harness.faults import FaultyModels, Outage, Sometimes

CONTEXT = CallContext.model_validate({"call_id": "CALL-B001", "client": "triage"})


def hits(chance: Sometimes, key: str, times: int = 40) -> list[bool]:
    return [chance(key) for _ in range(times)]


def test_sometimes_the_same_seed_breaks_the_same_requests() -> None:
    assert hits(Sometimes(7, 0.3), "a") == hits(Sometimes(7, 0.3), "a")


def test_sometimes_breaks_some_requests_and_not_others() -> None:
    assert set(hits(Sometimes(7, 0.3), "a")) == {True, False}


def test_sometimes_one_request_does_not_move_anothers_luck() -> None:
    alone = Sometimes(7, 0.3)
    after_others = Sometimes(7, 0.3)
    hits(after_others, "b")

    assert hits(after_others, "a") == hits(alone, "a")


class Answers:
    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        return reply.model_validate({})


class Nothing(Contract):
    pass


async def ask(models: FaultyModels, role: ModelRole) -> bool:
    try:
        await models.complete(CONTEXT, role, "", Nothing(), Nothing)
    except ModelUnavailable:
        return False
    return True


@pytest.mark.parametrize(
    ("role", "answered"), [(ModelRole.CRITIC, False), (ModelRole.TRIAGE, True)]
)
async def test_faulty_models_only_the_broken_role_is_unreachable(
    role: ModelRole, answered: bool
) -> None:
    models = FaultyModels(Answers(), ModelRole.CRITIC, Outage())

    assert await ask(models, role) is answered


async def test_faulty_models_counts_the_requests_it_failed() -> None:
    models = FaultyModels(Without(None, Answers()), ModelRole.CRITIC, Outage())
    await ask(models, ModelRole.CRITIC)
    await ask(models, ModelRole.TRIAGE)

    assert models.injected == 1
