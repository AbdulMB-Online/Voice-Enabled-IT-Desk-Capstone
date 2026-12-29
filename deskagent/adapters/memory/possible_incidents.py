from deskagent.contracts import PossibleIncident, ServiceId, SiteId

Fault = tuple[ServiceId, SiteId, str]


class MemoryPossibleIncidents:
    def __init__(self) -> None:
        self._groups: dict[Fault, tuple[PossibleIncident, ...]] = {}

    def replace(
        self,
        service_id: ServiceId,
        site_id: SiteId,
        symptom_code: str,
        found: tuple[PossibleIncident, ...],
    ) -> None:
        self._groups[service_id, site_id, symptom_code] = found

    def all(self) -> tuple[PossibleIncident, ...]:
        return tuple(group for fault in sorted(self._groups) for group in self._groups[fault])
