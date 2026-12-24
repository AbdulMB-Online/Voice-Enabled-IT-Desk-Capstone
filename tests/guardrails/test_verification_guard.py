"""At most two pushes, and a second only after an outage."""

import pytest

from deskagent.contracts import BlockReason, EmployeeId
from deskagent.guardrails.verification import PushOutcome, VerificationGuard
from deskagent.ports import Blocked

ANA, BEN = EmployeeId("EMP-1"), EmployeeId("EMP-2")


def after(*outcomes: PushOutcome) -> VerificationGuard:
    guard = VerificationGuard()
    for outcome in outcomes:
        guard.reserve(ANA)
        guard.settle(outcome)
    return guard


def refusal(guard: VerificationGuard, employee: EmployeeId = ANA) -> BlockReason:
    with pytest.raises(Blocked) as caught:
        guard.reserve(employee)
    return caught.value.reason


def test_approved_push_verifies_the_employee_it_was_sent_to() -> None:
    assert after(PushOutcome.APPROVED).verified == ANA


@pytest.mark.parametrize(
    "outcome", [outcome for outcome in PushOutcome if outcome is not PushOutcome.APPROVED]
)
def test_any_other_outcome_verifies_nobody(outcome: PushOutcome) -> None:
    assert after(outcome).verified is None


@pytest.mark.parametrize(
    ("outcomes", "reason"),
    [
        ([PushOutcome.DENIED], BlockReason.VERIFICATION_DENIED),
        ([PushOutcome.UNKNOWN], BlockReason.VERIFICATION_UNKNOWN),
        ([PushOutcome.UNAVAILABLE, PushOutcome.UNAVAILABLE], BlockReason.VERIFICATION_LIMIT),
        ([PushOutcome.UNAVAILABLE, PushOutcome.DENIED], BlockReason.VERIFICATION_DENIED),
        ([PushOutcome.APPROVED], BlockReason.ALREADY_VERIFIED),
    ],
)
def test_push_is_blocked_when_no_more_are_allowed(
    outcomes: list[PushOutcome], reason: BlockReason
) -> None:
    assert refusal(after(*outcomes)) is reason


def test_second_push_after_an_outage_can_verify() -> None:
    assert after(PushOutcome.UNAVAILABLE, PushOutcome.APPROVED).verified == ANA


def test_second_push_is_only_for_the_same_employee() -> None:
    assert refusal(after(PushOutcome.UNAVAILABLE), BEN) is BlockReason.VERIFICATION_LIMIT


def test_second_push_waits_for_the_first_to_be_answered() -> None:
    guard = VerificationGuard()
    guard.reserve(ANA)

    assert refusal(guard) is BlockReason.VERIFICATION_IN_PROGRESS


def test_push_that_was_never_sent_uses_no_attempt() -> None:
    guard = after(PushOutcome.NOT_SENT, PushOutcome.UNAVAILABLE, PushOutcome.NOT_SENT)

    guard.reserve(ANA)
    guard.settle(PushOutcome.APPROVED)

    assert guard.verified == ANA


def test_push_never_sent_does_not_tie_the_call_to_that_employee() -> None:
    guard = after(PushOutcome.NOT_SENT)

    guard.reserve(BEN)
    guard.settle(PushOutcome.APPROVED)

    assert guard.verified == BEN


def test_signed_in_caller_is_verified_without_a_push() -> None:
    guard = VerificationGuard()

    guard.signed_in(ANA)

    assert guard.verified == ANA


@pytest.mark.parametrize(("named", "verified"), [(ANA, ANA), (BEN, None), (None, None)])
def test_status_after_a_lost_answer_counts_only_for_the_employee_we_asked_about(
    named: EmployeeId | None, verified: EmployeeId | None
) -> None:
    guard = after(PushOutcome.UNKNOWN)

    guard.status_names(named)

    assert guard.verified == verified


@pytest.mark.parametrize("outcome", [PushOutcome.DENIED, PushOutcome.UNAVAILABLE])
def test_status_changes_nothing_when_the_answer_was_not_lost(outcome: PushOutcome) -> None:
    guard = after(outcome)

    guard.status_names(ANA)

    assert guard.verified is None


def test_answer_without_a_push_is_a_mistake_in_our_code() -> None:
    with pytest.raises(RuntimeError):
        VerificationGuard().settle(PushOutcome.APPROVED)


# Whether the next push is a resend, which the gateway waits before (VOI-6)


def test_first_push_is_not_a_resend() -> None:
    assert VerificationGuard().resend_due is False


@pytest.mark.parametrize("outcome", [PushOutcome.UNAVAILABLE, PushOutcome.NOT_SENT])
def test_push_after_one_that_failed_on_the_way_is_a_resend(outcome: PushOutcome) -> None:
    assert after(outcome).resend_due is True


def test_push_after_one_the_breaker_held_back_is_not_a_resend() -> None:
    assert after(PushOutcome.HELD_BACK).resend_due is False


def test_push_the_breaker_held_back_uses_no_attempt() -> None:
    guard = after(PushOutcome.HELD_BACK, PushOutcome.UNAVAILABLE, PushOutcome.APPROVED)

    assert guard.verified == ANA


@pytest.mark.parametrize(
    ("outcomes", "reason"),
    [
        ([PushOutcome.DENIED], BlockReason.VERIFICATION_DENIED),
        ([PushOutcome.UNAVAILABLE, PushOutcome.UNAVAILABLE], BlockReason.VERIFICATION_LIMIT),
        ([PushOutcome.APPROVED], BlockReason.ALREADY_VERIFIED),
    ],
)
def test_check_refuses_what_reserve_would_refuse(
    outcomes: list[PushOutcome], reason: BlockReason
) -> None:
    with pytest.raises(Blocked) as caught:
        after(*outcomes).check(ANA)

    assert caught.value.reason is reason


def test_check_reserves_nothing() -> None:
    guard = after(PushOutcome.UNAVAILABLE)
    guard.check(ANA)
    guard.check(ANA)
    guard.reserve(ANA)
    guard.settle(PushOutcome.APPROVED)

    assert guard.verified == ANA
