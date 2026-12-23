import pytest

from deskagent import ports

ERRORS = [
    ports.AttemptLimitReached,
    ports.CallNotActive,
    ports.CallerNotVerified,
    ports.IdentityUnavailable,
    ports.InvalidRequest,
    ports.NotAuthorized,
    ports.NotFound,
    ports.ServiceUnreachable,
    ports.WriteOutcomeUnknown,
    ports.ModelUnavailable,
    ports.ModelRefused,
    ports.ReplyDidNotFit,
    ports.StoreConflict,
    ports.StoreUnavailable,
    ports.ActionNotPermitted,
]


@pytest.mark.parametrize("error", ERRORS)
def test_port_error_is_caught_as_a_port_error(error: type[Exception]) -> None:
    assert issubclass(error, ports.PortError)


@pytest.mark.parametrize("error", ERRORS)
def test_port_error_has_a_message_without_being_given_one(error: type[Exception]) -> None:
    assert str(error())


def test_unverified_caller_is_a_kind_of_not_authorized() -> None:
    assert issubclass(ports.CallerNotVerified, ports.NotAuthorized)
