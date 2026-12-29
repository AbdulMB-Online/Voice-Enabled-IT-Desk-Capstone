"""`possible_incidents.json` in the run folder, for the desk lead (VOI-25)."""

from itertools import groupby
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from deskagent.adapters.files.atomic import replace_text
from deskagent.adapters.memory.possible_incidents import Fault, MemoryPossibleIncidents
from deskagent.contracts import PossibleIncident, ServiceId, SiteId
from deskagent.ports import StoreUnavailable

_SHAPE: TypeAdapter[tuple[PossibleIncident, ...]] = TypeAdapter(tuple[PossibleIncident, ...])


class FilePossibleIncidents:
    """Written whole after each change. It goes on from what a run that was cut short left."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._held = MemoryPossibleIncidents()
        for fault, groups in groupby(_read(path), key=_fault):
            self._held.replace(*fault, tuple(groups))
        self._write()

    def replace(
        self,
        service_id: ServiceId,
        site_id: SiteId,
        symptom_code: str,
        found: tuple[PossibleIncident, ...],
    ) -> None:
        self._held.replace(service_id, site_id, symptom_code, found)
        self._write()

    def all(self) -> tuple[PossibleIncident, ...]:
        return self._held.all()

    def _write(self) -> None:
        try:
            replace_text(self._path, _SHAPE.dump_json(self.all(), indent=1).decode() + "\n")
        except OSError:
            raise StoreUnavailable from None


def _fault(group: PossibleIncident) -> Fault:
    return group.service_id, group.site_id, group.symptom_code


def _read(path: Path) -> tuple[PossibleIncident, ...]:
    """A file that cannot be read holds only advice, so it is started again."""
    try:
        return _SHAPE.validate_json(path.read_bytes())
    except (OSError, ValidationError):
        return ()
