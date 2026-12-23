"""What a handoff says when nothing better can be sent.

In code and not in the settings, because these skip the checks on outgoing text. No numbers.
"""

from collections.abc import Mapping
from types import MappingProxyType

from deskagent.contracts import HandoffReason, RedactedText

HANDOFF_TEXTS: Mapping[HandoffReason, RedactedText] = MappingProxyType(
    {
        reason: RedactedText(text)
        for reason, text in {
            HandoffReason.CREDENTIAL_RESET: (
                "The caller asked for a password or sign-in reset. The voice desk made no change."
            ),
            HandoffReason.SUSPECTED_COMPROMISE: (
                "The caller reported something that may be a security problem. "
                "The voice desk made no change."
            ),
            HandoffReason.VERIFICATION_DENIED: (
                "The verification push was denied. Nothing private was read or changed."
            ),
            HandoffReason.VERIFICATION_UNAVAILABLE: (
                "The caller could not be verified. Nothing private was read or changed."
            ),
            HandoffReason.NOT_AUTHORIZED: (
                "The caller asked about a record they may not use. Nothing was shared or changed."
            ),
            HandoffReason.DELEGATE_CANNOT_REQUEST: (
                "The caller asked to submit a request for someone else, which a delegate "
                "may not do. No request was made."
            ),
            HandoffReason.NO_RESPONSE: "The caller stopped answering. Please follow up.",
            HandoffReason.RECORD_NOT_FOUND: (
                "The record the caller asked about could not be found. Please follow up."
            ),
            HandoffReason.CANNOT_DECIDE: (
                "The voice desk could not settle what the caller needs. Please follow up."
            ),
            HandoffReason.CRITIC_REFUSED: (
                "The change the caller asked for did not pass review. Please follow up."
            ),
            HandoffReason.DEPENDENCY_DOWN: (
                "A system the voice desk needs was not available. Check for a record of this "
                "call before making a new one."
            ),
        }.items()
    }
)
