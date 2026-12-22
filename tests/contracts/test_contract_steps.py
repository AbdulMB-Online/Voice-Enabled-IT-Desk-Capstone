from typing import Any

import pytest
from pydantic import ValidationError

from deskagent.contracts import ResolutionStep, StepKind

DETAILS: dict[StepKind, dict[str, Any]] = {
    StepKind.VERIFY: {"verification": "verified_session"},
    StepKind.LOOKUP: {"record": "resource", "record_id": "RES-451"},
    StepKind.READ_BACK: {"slot": "resource"},
    StepKind.CORRECTION: {"slot": "resource"},
    StepKind.INCIDENT_MATCH: {
        "incident_ref": "INC-1",
        "component": True,
        "site": True,
        "symptom": False,
        "open_at_call": True,
    },
    StepKind.ARTICLE_SELECTED: {"article_id": "KB-1", "device_image": "Harbor", "current": True},
    StepKind.INSTRUCT: {"article_id": "KB-1", "step": 1, "test": "still_failing"},
    StepKind.DECISION: {"outcome": "new_request", "rule_ids": ["access.new"]},
    StepKind.CRITIC_REVIEW: {"approved": True, "codes": []},
    StepKind.WRITE: {"write": "ticket", "reference": "IT-5001"},
    StepKind.HANDOFF: {"queue": "Q-SECOPS"},
}


def step(kind: StepKind, **extra: Any) -> dict[str, Any]:
    return {
        "seq": 1,
        "at": "2026-09-03T13:04:00",
        "actor": "triage",
        "detail": {"kind": kind, **DETAILS[kind], **extra},
        "result": "ok",
    }


@pytest.mark.parametrize("kind", list(StepKind))
def test_resolution_step_has_a_detail_for_every_kind(kind: StepKind) -> None:
    assert ResolutionStep.model_validate(step(kind)).detail.kind == kind


@pytest.mark.parametrize("kind", list(StepKind))
def test_resolution_step_has_no_room_for_a_name(kind: StepKind) -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        ResolutionStep.model_validate(step(kind, caller_name="Uma Eriksen"))


def test_resolution_step_evidence_cannot_be_free_text() -> None:
    data = {**step(StepKind.VERIFY), "evidence_ids": ["the caller said hello"]}

    with pytest.raises(ValidationError):
        ResolutionStep.model_validate(data)
