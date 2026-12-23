import pytest
from pydantic import ValidationError

from deskagent.contracts import JournalEntry

ENTRY = {"call_id": "C", "key": "k", "kind": "ticket", "target": "RES-1"}


@pytest.mark.parametrize(
    "fields",
    [
        {"state": "committed"},
        {"state": "pending", "reference": "IT-1"},
        {"state": "unknown", "reference": "IT-1"},
    ],
)
def test_journal_entry_has_a_reference_exactly_when_committed(fields: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="reference"):
        JournalEntry.model_validate({**ENTRY, **fields})
