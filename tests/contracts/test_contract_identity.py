import pytest
from pydantic import ValidationError

from deskagent.contracts import EmployeeId, IdentityResult, Verification

WHO = EmployeeId("EMP-6931")


@pytest.mark.parametrize("state", [Verification.VERIFIED_SESSION, Verification.VERIFIED_PUSH])
def test_identity_result_verified_without_an_employee_is_refused(state: Verification) -> None:
    with pytest.raises(ValidationError, match="verified"):
        IdentityResult(verification=state, attempts=0)


@pytest.mark.parametrize(
    "state", [Verification.DENIED, Verification.UNAVAILABLE, Verification.NOT_VERIFIED]
)
def test_identity_result_unverified_with_an_employee_is_refused(state: Verification) -> None:
    with pytest.raises(ValidationError, match="verified"):
        IdentityResult(verification=state, employee_id=WHO, attempts=1)


def test_identity_result_third_attempt_cannot_be_recorded() -> None:
    with pytest.raises(ValidationError):
        IdentityResult(verification=Verification.DENIED, attempts=3)
