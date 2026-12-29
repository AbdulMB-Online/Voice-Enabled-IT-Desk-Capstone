"""Identity verifies a phone caller: DESK-AUTH-2026 section 2 (VOI-15)."""

from dataclasses import replace

import pytest
from support.broken_service import broken_service, hang_up, in_turn
from support.broken_service import reply as reply_with
from support.call_agents import detail, the_facts
from support.gateway import GuardedWorld, speech
from support.service import connected
from support.world import ANA, CLEO

from deskagent.agents.identity import Identity
from deskagent.contracts import (
    Agent,
    BlockReason,
    CallContext,
    CallFacts,
    CallStatus,
    Channel,
    DetailStatus,
    Employee,
    EmployeeId,
    EmployeeMatches,
    EmployeeNumber,
    IdentityMethod,
    IdentityResult,
    InformTurn,
    PushResult,
    Verification,
    VerificationReply,
)
from deskagent.ports import (
    AttemptLimitReached,
    Blocked,
    CallNotActive,
    CircuitOpen,
    IdentityUnavailable,
    InvalidRequest,
    NotFound,
    PortError,
    ServiceUnreachable,
    VerificationOutcomeUnknown,
)

NUMBER = "E10001"  # Ana's


def reply(result: PushResult) -> VerificationReply:
    return VerificationReply(result=result, method=IdentityMethod.PUSH, employee_id=EmployeeId(ANA))


UNSENT = ServiceUnreachable()
APPROVED, DENIED = reply(PushResult.APPROVED), reply(PushResult.DENIED)


def verified(attempts: int) -> IdentityResult:
    return IdentityResult(
        verification=Verification.VERIFIED_PUSH, employee_id=EmployeeId(ANA), attempts=attempts
    )


def failed(verification: Verification, attempts: int) -> IdentityResult:
    return IdentityResult(verification=verification, attempts=attempts)


class ScriptedPushes:
    """The service's answer to each push. One more push than there are answers is an error."""

    def __init__(self, *answers: VerificationReply | Exception) -> None:
        self._answers = list(answers)
        self.sent: list[EmployeeId] = []

    async def verify(self, context: CallContext, employee_id: EmployeeId) -> VerificationReply:
        self.sent.append(employee_id)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def facts(number: str = NUMBER, status: DetailStatus = DetailStatus.CONFIRMED) -> CallFacts:
    said = {**detail(number), "status": status}
    return the_facts({"statement": "check my ticket"}, employee_number=said).model_copy(
        update={"channel": Channel.PHONE}
    )


class Check:
    """Identity behind the real gateway, over a service that answers as told."""

    def __init__(self, *answers: VerificationReply | Exception) -> None:
        self.world = GuardedWorld("CALL-PUSH")
        self.pushes = ScriptedPushes(*answers)
        self.world.service = replace(self.world.service, identity=self.pushes)
        self.world.connect()
        self._identity: Identity | None = None

    def directory_fails(self) -> list[EmployeeNumber]:
        """Every read fails. Gives the numbers looked up."""
        looked_up: list[EmployeeNumber] = []

        async def find(context: CallContext, number: EmployeeNumber) -> Employee | None:
            looked_up.append(number)
            raise ServiceUnreachable

        self.world.service.directory.find_by_number = find  # type: ignore[method-assign]
        return looked_up

    def status_is(self, answer: str | Exception | None) -> None:
        """Who the service says is verified, or the error it gives."""

        async def status(context: CallContext) -> CallStatus:
            if isinstance(answer, Exception):
                raise answer
            info = self.world.desk.calls[self.world.call_id]
            return CallStatus(
                call_id=info.call_id,
                channel=info.channel,
                started_at=info.started_at,
                started=True,
                ended=False,
                verified_employee_id=EmployeeId(answer) if answer else None,
            )

        self.world.service.queue.status = status  # type: ignore[method-assign]

    async def identify(self, given: CallFacts | None = None) -> IdentityResult:
        call_facts = (given or facts()).model_copy(update={"call_id": self.world.call_id})
        if self._identity is None:  # one per call. A test may have changed the world by now
            self._identity = Identity(self.world.ports(Agent.IDENTITY))
        return await self._identity.identify(call_facts)


@pytest.mark.parametrize(
    ("answers", "result"),
    [
        ((APPROVED,), verified(1)),
        ((DENIED,), failed(Verification.DENIED, 1)),
        ((IdentityUnavailable(), APPROVED), verified(2)),
        ((IdentityUnavailable(), DENIED), failed(Verification.DENIED, 2)),
        ((IdentityUnavailable(), IdentityUnavailable()), failed(Verification.UNAVAILABLE, 2)),
        ((ServiceUnreachable(), APPROVED), verified(1)),
        ((ServiceUnreachable(), IdentityUnavailable(), APPROVED), verified(2)),
        ((IdentityUnavailable(), ServiceUnreachable(), APPROVED), verified(2)),
        ((UNSENT, UNSENT), failed(Verification.UNAVAILABLE, 0)),
        ((IdentityUnavailable(), UNSENT, UNSENT), failed(Verification.UNAVAILABLE, 1)),
        ((UNSENT, IdentityUnavailable(), UNSENT), failed(Verification.UNAVAILABLE, 1)),
        ((CircuitOpen(),), failed(Verification.UNAVAILABLE, 0)),
        ((IdentityUnavailable(), CircuitOpen()), failed(Verification.UNAVAILABLE, 1)),
        ((AttemptLimitReached(),), failed(Verification.UNAVAILABLE, 1)),
        ((NotFound(),), failed(Verification.NOT_VERIFIED, 1)),
    ],
)
async def test_identity_each_answer_gives_its_result(
    answers: tuple[VerificationReply | Exception, ...], result: IdentityResult
) -> None:
    assert await Check(*answers).identify() == result


@pytest.mark.parametrize(
    ("answers", "pushes"),
    [
        ((APPROVED,), 1),
        ((DENIED,), 1),
        ((VerificationOutcomeUnknown(),), 1),
        ((AttemptLimitReached(),), 1),
        ((NotFound(),), 1),
        ((IdentityUnavailable(), IdentityUnavailable()), 2),
        ((UNSENT, UNSENT), 2),
        ((CircuitOpen(),), 1),
        ((UNSENT, DENIED), 2),
        ((UNSENT, IdentityUnavailable(), IdentityUnavailable()), 3),
    ],
)
async def test_identity_stops_asking_once_the_answer_is_final(
    answers: tuple[VerificationReply | Exception, ...], pushes: int
) -> None:
    check = Check(*answers)
    check.status_is(None)

    await check.identify()

    assert check.pushes.sent == [ANA] * pushes


@pytest.mark.parametrize(
    ("answers", "waits"),
    [
        ((APPROVED,), []),
        ((DENIED,), []),
        ((IdentityUnavailable(), APPROVED), [0.25]),
        ((UNSENT, APPROVED), [0.25]),
        ((CircuitOpen(),), []),
    ],
)
async def test_identity_adds_no_wait_to_the_gateways(
    answers: tuple[VerificationReply | Exception, ...], waits: list[float]
) -> None:
    check = Check(*answers)

    await check.identify()

    assert check.world.timer.waits == waits


@pytest.mark.parametrize(
    ("status", "result"),
    [
        (ANA, verified(1)),
        (None, failed(Verification.UNAVAILABLE, 1)),
        (CLEO, failed(Verification.UNAVAILABLE, 1)),
        (NotFound(), failed(Verification.UNAVAILABLE, 1)),
        (ServiceUnreachable(), failed(Verification.UNAVAILABLE, 1)),
    ],
)
async def test_identity_lost_answer_is_settled_by_the_calls_status(
    status: str | Exception | None, result: IdentityResult
) -> None:
    check = Check(VerificationOutcomeUnknown())
    check.status_is(status)

    assert await check.identify() == result


@pytest.mark.parametrize("refusal", [InvalidRequest(), CallNotActive()])
async def test_identity_push_the_service_refuses_is_raised_and_not_repeated(
    refusal: PortError,
) -> None:
    check = Check(refusal, APPROVED)

    with pytest.raises(type(refusal)):
        await check.identify()

    assert check.pushes.sent == [ANA]


async def test_identity_directory_that_is_down_is_raised() -> None:
    check = Check()
    check.directory_fails()

    with pytest.raises(PortError):
        await check.identify()


async def test_identity_leaves_retrying_the_directory_to_the_adapter() -> None:
    check = Check()
    looked_up = check.directory_fails()

    with pytest.raises(PortError):
        await check.identify()

    assert looked_up == [NUMBER]


async def test_identity_directory_that_fails_briefly_still_ends_in_a_push() -> None:
    """Over the real adapter, whose retries this relies on."""
    check = Check(APPROVED)
    ana = check.world.desk.employees[EmployeeId(ANA)]
    found = reply_with(200, EmployeeMatches(results=(ana,)).model_dump_json())
    with broken_service(in_turn(hang_up, hang_up, found)) as service:
        async with connected(service.url) as real:
            check.world.service = replace(check.world.service, directory=real.directory)
            check.world.connect()

            assert await check.identify() == verified(1)


async def test_identity_answer_lost_on_the_second_try_counts_both_attempts() -> None:
    check = Check(IdentityUnavailable(), VerificationOutcomeUnknown())
    check.status_is(ANA)

    assert await check.identify() == verified(2)


@pytest.mark.parametrize(
    "given",
    [
        pytest.param(facts(status=DetailStatus.HEARD), id="only heard"),
        pytest.param(facts("E99999"), id="not in the directory"),
        pytest.param(the_facts({"statement": "check my ticket"}), id="none given"),
    ],
)
async def test_identity_number_that_cannot_be_used_sends_no_push(given: CallFacts) -> None:
    check = Check()

    result = await check.identify(given)

    assert (result, check.pushes.sent) == (failed(Verification.NOT_VERIFIED, 0), [])


async def test_identity_number_keyed_in_is_used() -> None:
    assert await Check(APPROVED).identify(facts(status=DetailStatus.KEYED)) == verified(1)


@pytest.mark.parametrize("call", ["CALL-PUSH", "CALL-DENY", "CALL-OUTAGE", "CALL-TRANSIENT"])
async def test_identity_breaks_no_rule_of_the_service(call: str) -> None:
    world = await GuardedWorld(call).started()
    identity = Identity(world.ports(Agent.IDENTITY))

    await identity.identify(facts().model_copy(update={"call_id": world.call_id}))

    assert world.desk.violations == []


# The caller speaks before a push leaves, so the number is read back again (VOI-12)


async def spoken_over_the_second_push(*answers: VerificationReply | Exception) -> Check:
    """One push met an outage, and the caller spoke in the wait before the next."""
    check = Check(IdentityUnavailable(), *answers)
    await check.world.started()

    async def speak(_: float) -> None:
        check.world.caller.speaks_late(check.world.call_id, speech("wait", barge_in=True))

    check.world.timer.on_wait = speak
    with pytest.raises(Blocked, match=BlockReason.CALLER_SPOKE.value):
        await check.identify()
    check.world.timer.on_wait = None
    await check.world.ports(Agent.CONVERSATION).line.say(InformTurn(say="Of course."))
    return check


async def test_identity_asked_again_after_speech_counts_the_push_already_made() -> None:
    check = await spoken_over_the_second_push(APPROVED)

    assert await check.identify() == verified(2)


async def test_identity_asked_again_after_speech_never_sends_a_third_push() -> None:
    check = await spoken_over_the_second_push(IdentityUnavailable())

    result = await check.identify()

    assert (result, len(check.pushes.sent)) == (failed(Verification.UNAVAILABLE, 2), 2)
