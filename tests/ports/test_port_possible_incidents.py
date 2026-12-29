"""The list of possible incidents behaves the same in memory and in its file (VOI-25)."""

import json
from datetime import datetime
from pathlib import Path

import pytest

from deskagent.adapters.files import FilePossibleIncidents
from deskagent.adapters.memory import MemoryPossibleIncidents
from deskagent.contracts import CallId, PossibleIncident, ServiceId, SignalledCall, SiteId
from deskagent.ports import PossibleIncidentList, StoreUnavailable


def group(call_id: str, service_id: str = "SVC-1") -> PossibleIncident:
    return PossibleIncident(
        service_id=ServiceId(service_id),
        site_id=SiteId("SITE-1"),
        symptom_code="save_failure",
        calls=(
            SignalledCall(
                call_id=CallId(call_id), started_at=datetime(2026, 9, 3, 9), affected_count=1
            ),
        ),
    )


def replace(found: PossibleIncidentList, *groups: PossibleIncident, service: str = "SVC-1") -> None:
    found.replace(ServiceId(service), SiteId("SITE-1"), "save_failure", groups)


@pytest.fixture(params=["memory", "file"])
def listed(request: pytest.FixtureRequest, tmp_path: Path) -> PossibleIncidentList:
    if request.param == "memory":
        return MemoryPossibleIncidents()
    return FilePossibleIncidents(tmp_path / "possible_incidents.json")


def test_replace_puts_the_new_groups_in_place_of_that_faults_old_ones(
    listed: PossibleIncidentList,
) -> None:
    replace(listed, group("CALL-1"))
    replace(listed, group("CALL-2"))

    assert listed.all() == (group("CALL-2"),)


def test_replace_keeps_the_groups_of_other_faults(listed: PossibleIncidentList) -> None:
    replace(listed, group("CALL-1"))
    replace(listed, group("CALL-2", "SVC-2"), service="SVC-2")

    assert listed.all() == (group("CALL-1"), group("CALL-2", "SVC-2"))


def test_new_file_is_written_empty(tmp_path: Path) -> None:
    FilePossibleIncidents(tmp_path / "found.json")

    assert json.loads((tmp_path / "found.json").read_text()) == []


def test_file_from_before_a_crash_keeps_what_it_held(tmp_path: Path) -> None:
    replace(FilePossibleIncidents(tmp_path / "found.json"), group("CALL-1"))

    assert FilePossibleIncidents(tmp_path / "found.json").all() == (group("CALL-1"),)


def test_damaged_file_is_started_again(tmp_path: Path) -> None:
    (tmp_path / "found.json").write_text("{half")

    assert FilePossibleIncidents(tmp_path / "found.json").all() == ()


def test_file_that_cannot_be_written_raises_store_unavailable(tmp_path: Path) -> None:
    with pytest.raises(StoreUnavailable):
        FilePossibleIncidents(tmp_path / "no_such_folder" / "found.json")
