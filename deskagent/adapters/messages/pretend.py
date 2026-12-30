from datetime import datetime

from deskagent.ports import IncidentMessage


class PretendMessages:
    """Takes every message and sends none, for each run without real messages."""

    def __init__(self) -> None:
        self.emails: list[IncidentMessage] = []
        self.texts: list[str] = []

    async def send(self, message: IncidentMessage) -> None:
        self.emails.append(message)

    async def was_sent(self, marker: str, since: datetime) -> bool:
        return any(email.marker == marker for email in self.emails)

    async def send_text(self, text: str) -> None:
        self.texts.append(text)
