from typing import Any

import pytest
from pydantic import ValidationError

from deskagent.contracts import DECISION, HandOff, NeedMore, Proceed

RULE = {
    "rule_id": "access.new",
    "policy_id": "DESK-ACCESS-2026",
    "section": "1",
    "section_hash": "abc",
}
BASE = {"need_number": 1, "facts_revision": 1}
PROCEED: dict[str, Any] = {
    **BASE,
    "kind": "proceed",
    "outcome": "status_only",
    "case_type": "status_followup",
    "rules": [RULE],
}
HANDOFF: dict[str, Any] = {
    **BASE,
    "kind": "hand_off",
    "outcome": "secure_handoff",
    "case_type": "security",
    "queue": "Q-IDENTITY-RECOVERY",
    "reason": "credential_reset",
}


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        ({**BASE, "kind": "need_more", "wanted": {"kind": "detail", "slot": "resource"}}, NeedMore),
        (
            {
                **BASE,
                "kind": "need_more",
                "wanted": {"kind": "step", "article_id": "KB-1", "step": 1},
            },
            NeedMore,
        ),
        (PROCEED, Proceed),
        (HANDOFF, HandOff),
    ],
    ids=["detail", "step", "proceed", "hand-off"],
)
def test_decision_is_read_as_one_of_three_types(data: dict[str, Any], kind: type) -> None:
    assert type(DECISION.validate_python(data)) is kind


def test_proceed_without_a_policy_rule_is_refused() -> None:
    with pytest.raises(ValidationError):
        DECISION.validate_python({**PROCEED, "rules": []})


def test_proceed_cannot_propose_a_handoff_write() -> None:
    with pytest.raises(ValidationError):
        DECISION.validate_python({**PROCEED, "write": {"kind": "handoff", "queue": "Q-SECOPS"}})


def test_hand_off_outcome_must_be_a_handoff_outcome() -> None:
    with pytest.raises(ValidationError):
        DECISION.validate_python({**HANDOFF, "outcome": "new_request"})


def test_need_more_cannot_also_carry_an_outcome() -> None:
    data = {**BASE, "kind": "need_more", "wanted": {"kind": "detail", "slot": "scope"}}

    with pytest.raises(ValidationError, match="extra_forbidden"):
        DECISION.validate_python({**data, "outcome": "new_request"})


@pytest.mark.parametrize("outcome", ["secure_handoff", "security_escalation"])
def test_proceed_outcome_cannot_be_a_handoff(outcome: str) -> None:
    with pytest.raises(ValidationError, match="HandOff"):
        DECISION.validate_python({**PROCEED, "outcome": outcome})
