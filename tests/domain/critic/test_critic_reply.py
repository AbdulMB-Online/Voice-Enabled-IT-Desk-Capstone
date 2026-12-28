"""What the model's answer comes to. Anything but a plain yes is a no."""

import pytest

from deskagent.contracts import CriticCode
from deskagent.domain.critic.question import Answer, Reason, ReviewReply, codes_from

SECURITY = (CriticCode.SUSPECTED_COMPROMISE,)


def reply(answer: Answer, *reasons: Reason) -> ReviewReply:
    return ReviewReply(answer=answer, reasons=reasons)


def test_codes_from_a_plain_yes_are_none() -> None:
    assert codes_from(reply(Answer.APPROVE)) == ()


@pytest.mark.parametrize("answer", list(Answer))
def test_codes_from_an_answer_with_a_reason_refuse(answer: Answer) -> None:
    assert codes_from(reply(answer, Reason.WRONG_TARGET)) == (CriticCode.WRONG_TARGET,)


@pytest.mark.parametrize("answer", [Answer.REFUSE, Answer.UNSURE])
def test_codes_from_a_no_without_a_reason_still_refuse(answer: Answer) -> None:
    assert codes_from(reply(answer)) == (CriticCode.MISSING_EVIDENCE,)


def test_codes_from_repeated_reasons_are_given_once() -> None:
    said = reply(Answer.REFUSE, Reason.SUMMARY_OVERCLAIMS, Reason.SUMMARY_OVERCLAIMS)

    assert codes_from(said) == (CriticCode.SUMMARY_OVERCLAIMS,)


@pytest.mark.parametrize("answer", list(Answer))
def test_codes_from_a_sign_of_compromise_leave_only_that(answer: Answer) -> None:
    said = reply(answer, Reason.WRONG_TARGET, Reason.SUSPECTED_COMPROMISE)

    assert codes_from(said) == SECURITY


def test_every_reason_is_a_refusal_code() -> None:
    assert {reason.value for reason in Reason} <= {code.value for code in CriticCode}
