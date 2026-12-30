"""The words about an incident. They are fixed, and no model has a part in them."""

import json
from pathlib import Path
from string import Formatter
from typing import Annotated

from pydantic import AfterValidator, ConfigDict, ValidationError

from deskagent.contracts import Contract
from deskagent.ports import IncidentMessage, OpenedIncident

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "config" / "incident_email.json"
_BLANKS = frozenset({"reference", "service", "site", "team", "people", "since", "marker"})


class IncidentNames(Contract):
    service: str
    site: str
    team: str


class IncidentWordingError(Exception):
    """The file cannot be used. The message never echoes the file."""


def _known_blanks(text: str) -> str:
    if not {name for _, name, _, _ in Formatter().parse(text) if name is not None} <= _BLANKS:
        raise ValueError("there is a blank that nothing fills in")
    return text


def _with_marker(text: str) -> str:
    if "{marker}" not in text:
        raise ValueError("the subject needs {marker}, or a lost email could not be looked for")
    return text


_Text = Annotated[str, AfterValidator(_known_blanks)]


class IncidentWording(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    subject: Annotated[_Text, AfterValidator(_with_marker)]
    body: _Text
    short: _Text

    def about(self, incident: OpenedIncident, names: IncidentNames, marker: str) -> IncidentMessage:
        began = incident.reported_at
        facts = {
            "reference": incident.reference,
            "service": _one_line(names.service),
            "site": _one_line(names.site),
            "team": _one_line(names.team),
            "people": incident.affected_count,
            "since": f"{began.day} {began:%B %Y, %H:%M}",
            "marker": marker,
        }
        return IncidentMessage(
            site_id=incident.site_id,
            marker=marker,
            subject=self.subject.format(**facts),
            body=self.body.format(**facts),
            short=self.short.format(**facts),
        )


def _one_line(name: str) -> str:
    """A name is a record's text. A line break in a subject could start a header of its own."""
    return " ".join(name.split())


def load_incident_wording(path: Path = DEFAULT_FILE) -> IncidentWording:
    try:
        return IncidentWording.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError):
        raise IncidentWordingError(
            "the incident email file cannot be read or is not valid"
        ) from None
