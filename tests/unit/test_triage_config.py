"""The values Triage's decisions depend on come from a file and are checked at startup."""

import json
from datetime import date
from pathlib import Path

import pytest
from support.triage import CONFIG

from deskagent.agents.triage_config import DEFAULT_FILE, TriageConfigError, load_triage_config
from deskagent.contracts import AccessLevel, EmployeeId, Entitlement, ResourceId
from deskagent.domain.triage.access_history import History, classify_history


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "triage.json"
    path.write_text(text, encoding="utf-8")
    return path


GOOD = {
    "open_states": ["pending_owner", "in_fulfillment", "open"],
    "no_decision_markers": ["no owner decision recorded"],
    "owner_decision_markers": ["removed by the owner"],
    "job_markers": ["cleanup job"],
    "status_words": ["status", "check"],
    "access_words": ["access"],
    "own_ticket_phrases": ["my request"],
    "workspace_words": ["workspace"],
    "permission_words": ["permission"],
    "access_group": "GRP-ACCESS",
    "iam_group": "GRP-IAM",
    "desk_group": "GRP-DESK",
    "symptom_codes": ["slow_response"],
    "codes_not_compared": [],
    "security": json.loads(DEFAULT_FILE.read_text(encoding="utf-8"))["security"],
}


def test_load_triage_config_shipped_file_matches_the_build_set_values() -> None:
    shipped = load_triage_config()

    assert (shipped.open_states, shipped.no_decision_markers, shipped.access_group) == (
        CONFIG.open_states,
        CONFIG.no_decision_markers,
        CONFIG.access_group,
    )


def test_load_triage_config_shipped_status_words_include_the_obvious_ones() -> None:
    assert {"status", "check", "update"} <= load_triage_config().status_words


def test_load_triage_config_shipped_own_ticket_phrases_include_the_obvious_ones() -> None:
    assert {"my request", "ticket i opened"} <= load_triage_config().own_ticket_phrases


def test_load_triage_config_reads_a_good_file(tmp_path: Path) -> None:
    assert load_triage_config(write(tmp_path, json.dumps(GOOD))).access_group == "GRP-ACCESS"


@pytest.mark.parametrize(
    "change",
    [
        {"open_states": []},
        {"no_decision_markers": []},
        {"no_decision_markers": [" "]},
        {"owner_decision_markers": []},
        {"owner_decision_markers": [" "]},
        {"job_markers": [" "]},
        {"access_group": ""},
        {"access_group": "  "},
        {"surprise": 1},
        {"symptom_codes": []},
        {"symptom_codes": ["two words"]},
        {"codes_not_compared": ["no_such_code"]},
        {"security": {}},
        {"security": {**GOOD["security"], "secrets": [" "]}},
    ],
    ids=[
        "no open states",
        "no lost markers",
        "blank lost marker",
        "no owner markers",
        "blank owner marker",
        "blank job marker",
        "empty group",
        "blank group",
        "unknown key",
        "no symptom codes",
        "code with a space",
        "uncompared code not listed",
        "no security words",
        "blank secret word",
    ],
)
def test_load_triage_config_refuses_a_bad_file(tmp_path: Path, change: dict[str, object]) -> None:
    with pytest.raises(TriageConfigError):
        load_triage_config(write(tmp_path, json.dumps({**GOOD, **change})))


@pytest.mark.parametrize("text", ["not json", "[]"], ids=["not json", "not an object"])
def test_load_triage_config_refuses_text_that_is_not_a_config(tmp_path: Path, text: str) -> None:
    with pytest.raises(TriageConfigError):
        load_triage_config(write(tmp_path, text))


def test_load_triage_config_refuses_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(TriageConfigError):
        load_triage_config(tmp_path / "missing.json")


def test_load_triage_config_error_does_not_echo_the_file(tmp_path: Path) -> None:
    with pytest.raises(TriageConfigError) as caught:
        load_triage_config(write(tmp_path, json.dumps({**GOOD, "access_group": ""})))

    assert "GRP" not in str(caught.value)


@pytest.mark.parametrize(
    ("reason", "history"),
    [
        ("Removed by the workspace owner at project close", History.OWNER_REMOVED),
        ("Removed by workspace owner when the work ended", History.OWNER_REMOVED),
        ("Owner removed the member when the work ended", History.OWNER_REMOVED),
        ("Missing after the cutover; no owner decision recorded", History.LOST),
        ("Removed by a nightly cleanup job", History.LOST),
        ("Dropped in a directory resync", History.LOST),
        ("Owner removed the member; no owner decision recorded", History.LOST),
        # A job says how it was removed. With the owner named, the owner decided.
        ("Removed by the workspace owner via a cleanup job", History.OWNER_REMOVED),
        ("Owner removed the member in the directory resync", History.OWNER_REMOVED),
        ("Cleanup job ran; no owner decision recorded", History.LOST),
        ("Cleared by a script", History.UNCLEAR),
    ],
)
def test_shipped_markers_read_the_ways_the_service_words_a_removal(
    reason: str, history: History
) -> None:
    """The service's documents fix no wording. One the file does not know stays unclear."""
    shipped = load_triage_config()
    removed = Entitlement(
        employee_id=EmployeeId("EMP-1"),
        resource_id=ResourceId("RES-1"),
        level=AccessLevel.READ_ONLY,
        granted=date(2026, 1, 1),
        removed=date(2026, 5, 1),
        removed_reason=reason,
    )

    found = classify_history(
        (removed,),
        ResourceId("RES-1"),
        shipped.no_decision_markers,
        shipped.owner_decision_markers,
        shipped.job_markers,
    )

    assert found.history is history
