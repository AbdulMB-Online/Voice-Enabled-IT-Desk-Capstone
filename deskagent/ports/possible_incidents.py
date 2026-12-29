"""The suggestions the desk lead reads. Nothing in a call reads them (VOI-25)."""

from typing import Protocol

from deskagent.contracts import PossibleIncident, ServiceId, SiteId


class PossibleIncidentList(Protocol):
    def replace(
        self,
        service_id: ServiceId,
        site_id: SiteId,
        symptom_code: str,
        found: tuple[PossibleIncident, ...],
    ) -> None:
        """The groups of one fault, in place of those it had. Raises StoreUnavailable."""
        ...

    def all(self) -> tuple[PossibleIncident, ...]:
        """In a fixed order: by service, site and symptom, then the earliest call."""
        ...
