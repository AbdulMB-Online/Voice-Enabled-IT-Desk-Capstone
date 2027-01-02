"""Reading what the mock service recorded, for the dashboard. Only counts and IDs are kept."""

from pathlib import Path

import pytest
from support.service_state import state_file

from deskagent.adapters.files.service_records import ServiceRecordsError, read_service
from deskagent.observability.dashboard.records import ServiceCall


def test_read_service_counts_each_call_and_keeps_no_words(tmp_path: Path) -> None:
    held = read_service(state_file(tmp_path))

    # Five words heard, and five said by the desk.
    assert held.calls == (ServiceCall("CALL-1", 10, True, ("EMP-1",)),)


def test_read_service_of_a_damaged_file_is_refused(tmp_path: Path) -> None:
    state = state_file(tmp_path)
    state.write_text("not it", "utf-8")

    with pytest.raises(ServiceRecordsError, match="cannot be read"):
        read_service(state)


def test_read_service_does_not_create_a_missing_state_file(tmp_path: Path) -> None:
    with pytest.raises(ServiceRecordsError):
        read_service(tmp_path / "none.sqlite")

    assert not (tmp_path / "none.sqlite").exists()
