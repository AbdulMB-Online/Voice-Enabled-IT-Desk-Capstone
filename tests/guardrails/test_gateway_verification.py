"""Only the service can verify a caller, and no third push ever leaves."""

import asyncio
from dataclasses import replace

import pytest
from support.gateway import GuardedWorld, blocked, speech
from support.world import ANA, CLEO

from deskagent.contracts import (
    Agent,
    BlockReason,
    CallContext,
    CallId,
    CallStart,
    CallStatus,
    EmployeeId,
    IdentityMethod,
    InformTurn,
    PushResult,
    Session,
    VerificationReply,
)
from deskagent.ports import (
    Blocked,
    IdentityUnavailable,
    IdentityVerifier,
    NotFound,
    ServiceUnreachable,
    VerificationOutcomeUnknown,
)

APPROVED = VerificationReply(
    result=PushResult.APPROVED, method=IdentityMethod.PUSH, employee_id=EmployeeId(ANA)
)


class ScriptedIdentity:
    """Answers each push with the next item: a reply, an error, or None to wait for ever."""

    def __init__(self, *answers: VerificationReply | Exception | None) -> None:
        self.answers = list(answers)
        self.pushes = 0

    async def verify(self, context: CallContext, employee_id: EmployeeId) -> VerificationReply:
        self.pushes += 1
        answer = self.answers.pop(0)
        if answer is None:
            await asyncio.Event().wait()
            raise AssertionError
        if isinstance(answer, Exception):
            raise answer
        return answer


def with_identity(identity: IdentityVerifier) -> GuardedWorld:
    world = GuardedWorld("CALL-PUSH")
    world.service = replace(world.service, identity=identity)
    world.connect()
    return world


def status_answers(world: GuardedWorld, status: CallStatus) -> None:
    async def answer(context: CallContext) -> CallStatus:
        return status

    world.service.queue.status = answer  # type: ignore[method-assign]


def start_answers(world: GuardedWorld, start: CallStart) -> None:
    async def answer(context: CallContext) -> CallStart:
        return start

    world.service.caller.start = answer  # type: ignore[method-assign]


async def verified(world: GuardedWorld) -> bool:
    """Whether the guards now let Triage read Ana's own devices."""
    world.desk.state(world.call_id).verified = EmployeeId(ANA)
    request = world.ports(Agent.TRIAGE).personal.devices(
        world.context(Agent.TRIAGE), EmployeeId(ANA)
    )
    try:
        await request
    except Blocked:
        return False
    return True


async def test_an_approved_push_verifies_the_caller() -> None:
    world = with_identity(ScriptedIdentity(APPROVED))
    await world.push()

    assert await verified(world)


async def test_an_approval_for_someone_else_verifies_nobody() -> None:
    other = APPROVED.model_copy(update={"employee_id": EmployeeId(CLEO)})
    world = with_identity(ScriptedIdentity(other))
    with pytest.raises(VerificationOutcomeUnknown):
        await world.push()

    assert not await verified(world)


async def test_a_denied_push_is_never_followed_by_another() -> None:
    world = await GuardedWorld("CALL-DENY").started()
    await world.push()

    reason = await blocked(world.push())

    assert (reason, world.desk.violations) == (BlockReason.VERIFICATION_DENIED, [])


async def test_a_push_after_an_outage_may_be_tried_once_more() -> None:
    world = await GuardedWorld("CALL-TRANSIENT").started()
    with pytest.raises(IdentityUnavailable):
        await world.push()

    await world.push()

    assert world.desk.state(world.call_id).verified == ANA


async def test_a_third_push_never_leaves() -> None:
    world = await GuardedWorld("CALL-OUTAGE").started()
    for _ in range(2):
        with pytest.raises(IdentityUnavailable):
            await world.push()

    reason = await blocked(world.push())

    assert (reason, world.desk.state(world.call_id).attempts) == (
        BlockReason.VERIFICATION_LIMIT,
        2,
    )


async def test_a_push_that_never_left_uses_no_attempt() -> None:
    identity = ScriptedIdentity(ServiceUnreachable(), IdentityUnavailable(), APPROVED)
    world = with_identity(identity)
    with pytest.raises(ServiceUnreachable):
        await world.push()
    with pytest.raises(IdentityUnavailable):
        await world.push()

    assert await world.push() == APPROVED


@pytest.mark.parametrize("error", [VerificationOutcomeUnknown(), NotFound(), RuntimeError()])
async def test_a_push_with_no_clear_answer_is_never_followed_by_another(error: Exception) -> None:
    identity = ScriptedIdentity(error)
    world = with_identity(identity)
    with pytest.raises(type(error)):
        await world.push()

    reason = await blocked(world.push())

    assert (reason, identity.pushes) == (BlockReason.VERIFICATION_UNKNOWN, 1)


async def test_a_cancelled_push_is_never_followed_by_another() -> None:
    identity = ScriptedIdentity(None)
    world = with_identity(identity)
    push = asyncio.ensure_future(world.push())
    await asyncio.sleep(0)
    push.cancel()
    with pytest.raises(asyncio.CancelledError):
        await push

    reason = await blocked(world.push())

    assert (reason, identity.pushes) == (BlockReason.VERIFICATION_UNKNOWN, 1)


async def test_pushes_made_together_send_only_one() -> None:
    world = await GuardedWorld("CALL-PUSH").started()

    results = await asyncio.gather(*(world.push() for _ in range(5)), return_exceptions=True)

    assert (
        sum(isinstance(result, VerificationReply) for result in results),
        world.desk.state(world.call_id).attempts,
    ) == (1, 1)


async def test_a_caller_signed_in_to_the_app_needs_no_push() -> None:
    world = await GuardedWorld("CALL-APP").started()

    assert await blocked(world.push()) == BlockReason.ALREADY_VERIFIED


async def test_the_call_status_settles_a_push_whose_answer_was_lost() -> None:
    world = await GuardedWorld("CALL-PUSH").started()
    world.desk.lose_next_push_answer(world.call_id)
    with pytest.raises(VerificationOutcomeUnknown):
        await world.push()

    await world.ports(Agent.IDENTITY).status.status()

    assert await verified(world)


async def test_the_status_of_another_call_verifies_nobody() -> None:
    world = await GuardedWorld("CALL-PUSH").started()
    world.desk.lose_next_push_answer(world.call_id)
    with pytest.raises(VerificationOutcomeUnknown):
        await world.push()
    answer = await world.service.queue.status(world.context(Agent.IDENTITY))
    status_answers(world, answer.model_copy(update={"call_id": CallId("CALL-APP")}))

    assert await blocked(world.ports(Agent.IDENTITY).status.status()) == BlockReason.WRONG_CALL


async def test_an_opening_for_another_call_signs_nobody_in() -> None:
    world = GuardedWorld()
    opened = await world.service.caller.start(world.context(Agent.ORCHESTRATOR))
    start_answers(world, opened.model_copy(update={"call_id": CallId("CALL-PUSH")}))

    reason = await blocked(world.ports(Agent.ORCHESTRATOR).line.start())

    assert (reason, await verified(world)) == (BlockReason.WRONG_CALL, False)


async def test_a_session_the_service_did_not_verify_signs_nobody_in() -> None:
    world = GuardedWorld()
    opened = await world.service.caller.start(world.context(Agent.ORCHESTRATOR))
    unverified = Session(employee_id=EmployeeId(ANA), verified=False)
    start_answers(world, opened.model_copy(update={"session": unverified}))
    await world.started()

    assert not await verified(world)


# Speech after the caller agreed to their number, before the push leaves (VOI-12)

WAIT = speech("wait", barge_in=True)


async def spoken_over(*answers: VerificationReply | Exception) -> tuple[GuardedWorld, BlockReason]:
    """The caller spoke before the first push could leave."""
    world = await with_identity(ScriptedIdentity(*answers)).started()
    world.caller.speaks_late(world.call_id, WAIT)
    return world, await blocked(world.push())


def pushes(world: GuardedWorld) -> int:
    identity = world.service.identity
    assert isinstance(identity, ScriptedIdentity)
    return identity.pushes


async def test_speech_after_the_number_was_agreed_stops_the_push() -> None:
    world, reason = await spoken_over()

    assert (reason, pushes(world)) == (BlockReason.CALLER_SPOKE, 0)


async def test_a_push_stopped_by_speech_is_traced() -> None:
    world, _ = await spoken_over()

    assert await world.blocks() == [(Agent.IDENTITY, "verify", "caller_spoke")]


async def test_a_push_stopped_by_speech_uses_no_attempt() -> None:
    world, _ = await spoken_over(IdentityUnavailable(), APPROVED)
    await world.ports(Agent.CONVERSATION).line.say(InformTurn(say="Of course."))
    with pytest.raises(IdentityUnavailable):
        await world.push()

    await world.push()

    assert await verified(world)


async def test_a_push_stopped_by_speech_may_go_to_a_corrected_number() -> None:
    corrected = APPROVED.model_copy(update={"employee_id": EmployeeId(CLEO)})
    world, _ = await spoken_over(corrected)
    await world.ports(Agent.CONVERSATION).line.say(InformTurn(say="Of course."))

    assert await world.push(CLEO) == corrected


async def test_speech_during_the_wait_stops_the_second_push() -> None:
    world = await with_identity(ScriptedIdentity(IdentityUnavailable(), APPROVED)).started()
    with pytest.raises(IdentityUnavailable):
        await world.push()

    async def speak(_: float) -> None:
        world.caller.speaks_late(world.call_id, WAIT)

    world.timer.on_wait = speak

    assert (await blocked(world.push()), pushes(world)) == (BlockReason.CALLER_SPOKE, 1)


async def test_speech_after_a_denied_push_does_not_hide_the_denial() -> None:
    denied = APPROVED.model_copy(update={"result": PushResult.DENIED})
    world = await with_identity(ScriptedIdentity(denied)).started()
    await world.push()
    world.caller.speaks_late(world.call_id, WAIT)

    assert await blocked(world.push()) == BlockReason.VERIFICATION_DENIED
