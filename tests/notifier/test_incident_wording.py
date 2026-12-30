"""What a site is told about an incident: fixed words, and facts from records only (VOI-17)."""

import json
from pathlib import Path

import pytest
from support.notices import NAMES, OPENED

from deskagent.notifier.wording import (
    IncidentWording,
    IncidentWordingError,
    load_incident_wording,
)

FACTS = ("INC-9001", "Mail", "Harbor Point", "12", "3 September 2026, 13:04", "Messaging")

WORDING = IncidentWording(
    subject="{service} at {site} [{marker}]",
    body="{reference}: {service}, {site}, {people} people since {since}. {team} has it.",
    short="{reference}: {service} at {site}",
)


def test_incident_wording_fills_in_the_facts_of_the_incident() -> None:
    assert WORDING.about(OPENED, NAMES, "INC-9001/ab12").body == (
        "INC-9001: Mail, Harbor Point, 12 people since 3 September 2026, 13:04. Messaging has it."
    )


def test_incident_wording_keeps_a_name_on_one_line() -> None:
    names = NAMES.model_copy(update={"service": "Mail\r\nBcc: someone"})

    assert WORDING.about(OPENED, names, "M").subject == "Mail Bcc: someone at Harbor Point [M]"


def test_incident_wording_that_ships_says_only_what_was_agreed() -> None:
    message = load_incident_wording().about(OPENED, NAMES, "INC-9001/ab12")

    assert [fact in message.body for fact in FACTS] == [True] * len(FACTS)


@pytest.mark.parametrize(
    "change",
    [
        {"subject": "{service} at {site}"},  # it could not be found again
        {"body": "{caller} says so"},
        {"body": "{reference.__class__}"},
        {"short": ""},
        {"extra": "words"},
    ],
)
def test_incident_wording_file_with_the_wrong_blanks_is_refused(
    tmp_path: Path, change: dict[str, str]
) -> None:
    file = tmp_path / "wording.json"
    file.write_text(json.dumps({**WORDING.model_dump(), **change}), encoding="utf-8")

    with pytest.raises(IncidentWordingError):
        load_incident_wording(file)


def test_incident_wording_file_that_is_missing_is_refused(tmp_path: Path) -> None:
    with pytest.raises(IncidentWordingError):
        load_incident_wording(tmp_path / "none.json")
