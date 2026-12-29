"""What became of a run's incident emails, in numbers and in words."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Self

from deskagent.ports import EmailState, IncidentEmail


@dataclass(frozen=True)
class EmailReport:
    sent: int
    not_needed: int
    refused: int
    to_send: int
    to_check: int  # one may have left, so a person has to look
    real: bool

    @classmethod
    def of(cls, emails: Iterable[IncidentEmail], *, real: bool) -> Self:
        states = Counter(email.state for email in emails)
        return cls(
            sent=states[EmailState.SENT],
            not_needed=states[EmailState.NOT_NEEDED],
            refused=states[EmailState.REFUSED],
            to_send=states[EmailState.WAITING],
            to_check=states[EmailState.SENDING] + states[EmailState.UNSURE],
            real=real,
        )

    def __str__(self) -> str:
        parts = {
            "sent": self.sent,
            "not needed": self.not_needed,
            "refused": self.refused,
            "still to send (use --recover)": self.to_send,
            "that may have been sent, to check in incident_emails.json": self.to_check,
        }
        words = ", ".join(f"{count} {what}" for what, count in parts.items() if count)
        if not words:
            return "none"
        return words if self.real else f"{words} (pretend only: real messages are off)"
