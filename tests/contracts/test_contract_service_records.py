"""Records as the service returns them. Its documents do not fix every field's form."""

from datetime import datetime

import pytest

from deskagent.contracts.service_records import Incident

OPEN = {
    "incident_ref": "INC-100",
    "title": "Project Workspaces: save errors",
    "component_id": "CMP-2",
    "sites": ["SITE-1"],
    "opened_at": "2026-09-03T08:00",
    "resolved_at": None,
    "status": "open",
    "summary": "Changes are refused when users save.",
    "owner_group": "GRP-PLATFORM",
}


@pytest.mark.parametrize(
    ("given", "read"),
    [
        ("2026-09-03T14:30", datetime(2026, 9, 3, 14, 30)),
        ("14:30", "14:30"),
        (None, None),
    ],
    ids=["a-date-and-time", "a-time-of-day", "none"],
)
def test_incident_next_update_is_read_in_any_form_the_service_gives(
    given: str | None, read: object
) -> None:
    assert Incident.model_validate({**OPEN, "next_update": given}).next_update == read
