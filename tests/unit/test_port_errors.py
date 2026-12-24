import pytest

from deskagent import ports
from deskagent.contracts import BlockReason

ERRORS = [
    ports.AttemptLimitReached,
    ports.CallNotActive,
    ports.CallerNotVerified,
    ports.IdentityUnavailable,
    ports.InvalidRequest,
    ports.NotAuthorized,
    ports.NotFound,
    ports.ServiceUnreachable,
    ports.UnexpectedReply,
    ports.VerificationOutcomeUnknown,
    ports.TurnOutcomeUnknown,
    ports.WriteAnswerLost,
    ports.WriteOutcomeUnknown,
    ports.ModelUnavailable,
    ports.ModelRefused,
    ports.ReplyDidNotFit,
    ports.StoreConflict,
    ports.StoreUnavailable,
    ports.ActionNotPermitted,
    ports.CircuitOpen,
    ports.AuthorityNotChecked,
]


@pytest.mark.parametrize("error", ERRORS)
def test_port_error_is_caught_as_a_port_error(error: type[Exception]) -> None:
    assert issubclass(error, ports.PortError)


@pytest.mark.parametrize("error", ERRORS)
def test_port_error_has_a_message_without_being_given_one(error: type[Exception]) -> None:
    assert str(error())


def test_unverified_caller_is_a_kind_of_not_authorized() -> None:
    assert issubclass(ports.CallerNotVerified, ports.NotAuthorized)


def test_write_with_a_lost_answer_is_a_write_with_an_unknown_outcome() -> None:
    assert issubclass(ports.WriteAnswerLost, ports.WriteOutcomeUnknown)


def test_only_lost_connections_count_as_transport_failures() -> None:
    counted = {error for error in ERRORS if issubclass(error, ports.TransportFailure)}

    assert counted == {
        ports.ServiceUnreachable,
        ports.VerificationOutcomeUnknown,
        ports.TurnOutcomeUnknown,
        ports.WriteAnswerLost,
        ports.CircuitOpen,  # by kind only: the breaker that raises it never counts it
    }


def test_circuit_open_is_handled_as_a_request_that_never_left() -> None:
    assert issubclass(ports.CircuitOpen, ports.ServiceUnreachable)


def test_blocked_is_a_port_error_that_names_its_reason() -> None:
    error = ports.Blocked(BlockReason.NOT_CONFIRMED)

    assert (isinstance(error, ports.PortError), str(error)) == (True, "blocked: not_confirmed")
