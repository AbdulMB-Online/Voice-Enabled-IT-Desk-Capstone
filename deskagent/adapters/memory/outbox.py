from collections.abc import Iterable

from deskagent.ports import IncidentEmail


class MemoryOutbox:
    def __init__(self, held: Iterable[IncidentEmail] = ()) -> None:
        self._held = {email.incident.reference: email for email in held}

    async def add(self, email: IncidentEmail) -> None:
        self._held.setdefault(email.incident.reference, email)

    async def update(self, email: IncidentEmail) -> None:
        self._held[email.incident.reference] = email

    async def all(self) -> tuple[IncidentEmail, ...]:
        return tuple(self._held.values())
