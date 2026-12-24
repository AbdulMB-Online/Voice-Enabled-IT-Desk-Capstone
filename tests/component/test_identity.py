"""Identity verifies a phone caller: DESK-AUTH-2026 section 2 (VOI-15)."""

from dataclasses import replace

import pytest
from support.call_agents import detail, the_facts
from support.gateway import GuardedWorld
from support.world import ANA, CLEO

from deskagent.agents.identity import Identity
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    CallStatus,
    Channel,
    DetailStatus,
    EmployeeId,
    IdentityMethod,
    IdentityResult,
    PushResult,
    Verification,
    VerificationReply,
)
from deskagent.ports import (
    AttemptLimitReached,
    IdentityUnavailable,
    NotFound,
    ServiceUnreachable,
    VerificationOutcomeUnknown,
)

NUMBER = "E10001"  # Ana's
WAIT = 2.5


def reply(result: PushResult) -> VerificationReply:
    return VerificationReply(result=result, method=IdentityMethod.PUSH, employee_id=EmployeeId(ANA))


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


class Waits:
    def __init__(self) -> None:
        self.seconds: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.seconds.append(seconds)


def facts(number: str = NUMBER, status: DetailStatus = DetailStatus.CONFIRMED) -> CallFacts:
    said = {**detail(number), "status": status}
    return the_facts({"statement": "check my ticket"}, employee_number=said).model_copy(
        update={"channel": Channel.PHONE}
    )


class Check:
    """Identity behind the real gateway, over a service that answers as told."""

    def __init__(self, *answers: VerificationReply | Exception) -> None:
        self.world = GuardedWorld("CALL-PUSH")
        self.pushes, self.waits = ScriptedPushes(*answers), Waits()
        self.world.service = replace(self.world.service, identity=self.pushes)
        self.world.connect()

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
        identity = Identity(self.world.ports(Agent.IDENTITY), self.waits, retry_wait_seconds=WAIT)
        return await identity.identify(call_facts)


@pytest.mark.parametrize(
    ("answers", "result"),
    [
        ((APPROVED,), verified(1)),
        ((DENIED,), failed(Verification.DENIED, 1)),
        ((IdentityUnavailable(), APPROVED), verified(2)),
        ((IdentityUnavailable(), DENIED), failed(Verification.DENIED, 2)),
        ((IdentityUnavailable(), IdentityUnavailable()), failed(Verification.UNAVAILABLE, 2)),
        ((ServiceUnreachable(), APPROVED), verified(1)),
        ((ServiceUnreachable(), IdentityUnavailable()), failed(Verification.UNAVAILABLE, 1)),
        ((IdentityUnavailable(), ServiceUnreachable()), failed(Verification.UNAVAILABLE, 1)),
        ((ServiceUnreachable(), ServiceUnreachable()), failed(Verification.UNAVAILABLE, 0)),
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
        ((ServiceUnreachable(), ServiceUnreachable()), 2),
    ],
)
async def test_identity_sends_no_push_beyond_what_the_policy_allows(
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
        ((IdentityUnavailable(), APPROVED), [WAIT]),
        ((IdentityUnavailable(), IdentityUnavailable()), [WAIT]),
    ],
)
async def test_identity_waits_only_before_the_second_try(
    answers: tuple[VerificationReply | Exception, ...], waits: list[float]
) -> None:
    check = Check(*answers)

    await check.identify()

    assert check.waits.seconds == waits


@pytest.mark.parametrize(
    ("status", "result"),
    [
        (ANA, verified(1)),
        (None, failed(Verification.UNAVAILABLE, 1)),
        (CLEO, failed(Verification.UNAVAILABLE, 1)),
        (ServiceUnreachable(), failed(Verification.UNAVAILABLE, 1)),
    ],
)
async def test_identity_lost_answer_is_settled_by_the_calls_status(
    status: str | Exception | None, result: IdentityResult
) -> None:
    check = Check(VerificationOutcomeUnknown())
    check.status_is(status)

    assert await check.identify() == result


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
    identity = Identity(world.ports(Agent.IDENTITY), Waits(), retry_wait_seconds=WAIT)

    await identity.identify(facts().model_copy(update={"call_id": world.call_id}))

    assert world.desk.violations == []
