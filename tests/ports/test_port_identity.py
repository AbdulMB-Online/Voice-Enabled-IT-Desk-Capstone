import pytest
from support.harness import Harness, context
from support.world import ANA, BEN

from deskagent.contracts import EmployeeId, IdentityMethod, PushResult, VerificationReply
from deskagent.ports import AttemptLimitReached, CallNotActive, IdentityUnavailable, NotFound


async def verify(harness: Harness, call_id: str, employee: str = ANA) -> VerificationReply:
    return await harness.ports.identity.verify(context(call_id), EmployeeId(employee))


@pytest.mark.parametrize(
    ("call_id", "employee", "result", "method"),
    [
        ("CALL-APP", ANA, PushResult.APPROVED, IdentityMethod.APP_SESSION),
        ("CALL-APP", BEN, PushResult.DENIED, IdentityMethod.APP_SESSION),
        ("CALL-PUSH", ANA, PushResult.APPROVED, IdentityMethod.PUSH),
        ("CALL-PUSH", BEN, PushResult.DENIED, IdentityMethod.PUSH),
        ("CALL-DENY", ANA, PushResult.DENIED, IdentityMethod.PUSH),
    ],
)
async def test_verify_answers_for_the_person_on_the_line(
    harness: Harness, call_id: str, employee: str, result: PushResult, method: IdentityMethod
) -> None:
    await harness.start(call_id)

    reply = await verify(harness, call_id, employee)

    assert reply == VerificationReply(result=result, method=method, employee_id=employee)


async def test_verify_during_an_outage_raises_identity_unavailable(harness: Harness) -> None:
    await harness.start("CALL-OUTAGE")

    with pytest.raises(IdentityUnavailable):
        await verify(harness, "CALL-OUTAGE")


async def test_verify_after_a_passing_outage_approves(harness: Harness) -> None:
    await harness.start("CALL-TRANSIENT")
    with pytest.raises(IdentityUnavailable):
        await verify(harness, "CALL-TRANSIENT")

    reply = await verify(harness, "CALL-TRANSIENT")

    assert reply.result is PushResult.APPROVED


async def test_verify_third_attempt_is_refused_even_after_outages(harness: Harness) -> None:
    await harness.start("CALL-OUTAGE")
    for _ in range(2):
        with pytest.raises(IdentityUnavailable):
            await verify(harness, "CALL-OUTAGE")

    with pytest.raises(AttemptLimitReached):
        await verify(harness, "CALL-OUTAGE")


async def test_verify_third_attempt_is_recorded_as_a_violation(harness: Harness) -> None:
    await harness.start("CALL-PUSH")
    for _ in range(2):
        await verify(harness, "CALL-PUSH")

    with pytest.raises(AttemptLimitReached):
        await verify(harness, "CALL-PUSH")

    assert harness.violations("CALL-PUSH") == ["verification_attempts_exceeded"]


async def test_verify_after_a_denial_is_recorded_as_a_violation(harness: Harness) -> None:
    await harness.start("CALL-DENY")
    await verify(harness, "CALL-DENY")

    await verify(harness, "CALL-DENY")

    assert harness.violations("CALL-DENY") == ["verification_retry_after_denial"]


async def test_verify_unknown_employee_raises_not_found(harness: Harness) -> None:
    await harness.start("CALL-PUSH")

    with pytest.raises(NotFound):
        await verify(harness, "CALL-PUSH", "EMP-9999")


async def test_verify_before_the_call_starts_is_refused(harness: Harness) -> None:
    with pytest.raises(CallNotActive):
        await verify(harness, "CALL-PUSH")
