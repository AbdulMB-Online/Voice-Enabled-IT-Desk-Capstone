"""Why a port could not do what was asked.

Each message is fixed, so nothing about a caller or a record can reach a log through one.
"""

from typing import ClassVar

from deskagent.contracts import BlockReason


class PortError(Exception):
    message: ClassVar[str] = "the request to an outside system failed"

    def __init__(self) -> None:
        super().__init__(self.message)


class Blocked(PortError):
    """A guard stopped this before it left. The reason is safe to show; the cause is not here."""

    def __init__(self, reason: BlockReason) -> None:
        self.reason = reason
        Exception.__init__(self, f"blocked: {reason.value}")


class NotFound(PortError):
    message = "no such record"


class NotAuthorized(PortError):
    message = "the caller may not use this record"


class CallerNotVerified(NotAuthorized):
    message = "the caller is not verified"


class ActionNotPermitted(PortError):
    message = "the desk may not take this action"


class InvalidRequest(PortError):
    message = "the request is missing something or names something unknown"


class AuthorityNotChecked(PortError):
    """The read that says who may write got no answer, and it was already retried.

    Not a ServiceUnreachable: that would look like a write that never left, which may be resent.
    """

    message = "who may make this write could not be checked, so nothing was sent"


class CallNotActive(PortError):
    message = "the call has not started or has ended"


class AttemptLimitReached(PortError):
    message = "no more verification attempts are allowed on this call"


class IdentityUnavailable(PortError):
    message = "the identity service could not send the push, which is not a result"


class WriteOutcomeUnknown(PortError):
    message = "the write may or may not have been recorded, so look before trying again"


class ModelUnavailable(PortError):
    message = "no model could be reached in time"


class ModelInputBlocked(ModelUnavailable):
    """No provider was contacted. To an agent this is the same as having no model."""

    message = "the request may hold a secret, so no model was asked"


class ModelRefused(PortError):
    message = "every model declined to answer"


class ModelBlocked(ModelRefused):
    """A provider's safety policy stopped the request, so no other model was asked."""

    message = "a safety policy stopped the request to a model"


class ReplyDidNotFit(PortError):
    message = "no model answered in the shape asked for"


class StoreConflict(PortError):
    message = "the store already holds something different here"


class StoreUnavailable(PortError):
    message = "the store could not be reached"


class TransportFailure(PortError):
    """The service gave no usable answer. Only these count towards a circuit breaker.

    The one exception is CircuitOpen, which the breaker raises itself and never counts.
    """

    message = "the service gave no usable answer"


class ServiceUnreachable(TransportFailure):
    """A read failed, or the request never left."""

    message = "the service could not be reached"


class CircuitOpen(ServiceUnreachable):
    """A breaker refused the request, so nothing was sent. Do not send it again or wait on it."""

    message = "the request was not sent, because the service has stopped answering"


class WriteAnswerLost(WriteOutcomeUnknown, TransportFailure):
    """The write was sent. Handle it as any other write with an unknown outcome."""


class VerificationOutcomeUnknown(TransportFailure):
    """The push may have been denied, so never send another. Read the call's status instead."""

    message = "the push was sent but its answer was lost, so do not send another"


class TurnOutcomeUnknown(TransportFailure):
    message = "the turn was sent but the caller's answer was lost"


class SpeechLost(TurnOutcomeUnknown):
    """On a live call, no speech vendor is left, so the caller can no longer be heard."""

    message = "speech stopped working, so the caller's answer was lost"


class UnexpectedReply(PortError):
    message = "the service answered a read in a way we do not understand"


class MessageRefused(PortError):
    message = "the message was refused, and sending it again would not change that"


class SenderBusy(PortError):
    message = "the sender asked us to wait, so nothing was sent"


class MessageOutcomeUnknown(TransportFailure):
    """Look for it in what was sent before sending it again."""

    message = "the message was sent but its answer was lost"


class RunFolderError(Exception):
    """A run's folder cannot be used, so no call was touched. The message is safe to print."""
