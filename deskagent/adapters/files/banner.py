"""The incidents nobody could be emailed about, for a page or a screen to show."""

import json
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from deskagent.adapters.files.atomic import replace_text
from deskagent.contracts import IncidentRef
from deskagent.ports import StoreUnavailable

_SHAPE = TypeAdapter(dict[str, str])


class FileBanner:
    def __init__(self, path: Path) -> None:
        self._path = path

    async def show(self, reference: IncidentRef, text: str) -> None:
        text_of = {**self._shown(), reference: text}
        try:
            replace_text(self._path, json.dumps(text_of, indent=1) + "\n")
        except OSError:
            raise StoreUnavailable from None

    def _shown(self) -> dict[str, str]:
        """A damaged file is started again: a new notice matters more than an old one."""
        try:
            return _SHAPE.validate_json(self._path.read_bytes())
        except (OSError, ValidationError):
            return {}
