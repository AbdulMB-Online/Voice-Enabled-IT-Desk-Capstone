import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from deskagent.contracts import Outcome, SubmissionEntry

ROOT = Path(__file__).resolve().parents[2]
ENTRY: dict[str, Any] = {
    "call_id": "CALL-B011",
    "outcome": "new_request",
    "case_type": "service_request",
    "verification": "verified_session",
    "caller_employee_id": "EMP-6931",
    "service_id": "RES-451",
    "reference": "IT-5001",
    "next_owner": "GRP-ACCESS",
    "article_id": None,
    "affected_count": None,
    "deadline": None,
    "citations": [],
    "note": "Read-only access requested.",
}


def test_submission_entry_has_the_fields_the_checker_reads() -> None:
    source = (ROOT / "tools/evaluate.py").read_text(encoding="utf-8")
    listed = source.split("FIELDS = [", 1)[1].split("]", 1)[0]

    assert set(SubmissionEntry.model_fields) == {"call_id", *json.loads(f"[{listed}]")}


def test_outcome_values_match_the_checker() -> None:
    source = (ROOT / "tools/evaluate.py").read_text(encoding="utf-8")
    listed = source.split("OUTCOMES = {", 1)[1].split("}", 1)[0]

    assert set(Outcome) == set(json.loads(f"[{listed}]"))


def test_submission_entry_names_a_caller_who_was_not_verified_is_refused() -> None:
    with pytest.raises(ValidationError, match="caller"):
        SubmissionEntry.model_validate({**ENTRY, "verification": "denied"})


@pytest.mark.parametrize("outcome", ["secure_handoff", "security_escalation"])
def test_submission_entry_handoff_with_a_reference_is_refused(outcome: str) -> None:
    with pytest.raises(ValidationError, match="reference"):
        SubmissionEntry.model_validate({**ENTRY, "outcome": outcome})


def test_submission_entry_writes_empty_text_for_an_unverified_handoff() -> None:
    entry = SubmissionEntry.model_validate(
        {
            **ENTRY,
            "outcome": "secure_handoff",
            "verification": "denied",
            "caller_employee_id": "",
            "reference": "",
        }
    )

    assert json.loads(entry.model_dump_json())["caller_employee_id"] == ""


def test_submission_citation_with_a_short_quote_is_refused() -> None:
    citation = {"claim": "c", "source_id": "DESK-ACCESS-2026", "quote": "too short"}

    with pytest.raises(ValidationError):
        SubmissionEntry.model_validate({**ENTRY, "citations": [citation]})


def test_submission_entry_verified_without_a_caller_is_refused() -> None:
    with pytest.raises(ValidationError, match="caller"):
        SubmissionEntry.model_validate({**ENTRY, "caller_employee_id": ""})
