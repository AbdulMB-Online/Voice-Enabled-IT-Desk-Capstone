from typing import Any

import pytest
from pydantic import ValidationError

from deskagent.contracts import Confirmation, CriticCode, CriticVerdict, Receipt


@pytest.mark.parametrize(
    "data",
    [
        {"approved": True, "codes": ["wrong_target"]},
        {"approved": False, "codes": []},
    ],
    ids=["approved-with-codes", "refused-without-codes"],
)
def test_critic_verdict_codes_must_match_the_answer(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="codes"):
        CriticVerdict.model_validate({"proposal_fingerprint": "f", **data})


def test_critic_verdict_unknown_code_is_refused() -> None:
    with pytest.raises(ValidationError):
        CriticVerdict.model_validate(
            {"proposal_fingerprint": "f", "approved": False, "codes": ["do_it_anyway"]}
        )


def test_critic_verdict_can_say_a_compromise_is_suspected() -> None:
    verdict = CriticVerdict.model_validate(
        {"proposal_fingerprint": "f", "approved": False, "codes": ["suspected_compromise"]}
    )

    assert verdict.codes == (CriticCode.SUSPECTED_COMPROMISE,)


def test_confirmation_records_the_revision_the_caller_agreed_to() -> None:
    answer = Confirmation(action_fingerprint="f", facts_revision=3, agreed=True, turn=9)

    assert answer.facts_revision == 3


def test_receipt_without_a_reference_is_refused() -> None:
    with pytest.raises(ValidationError):
        Receipt.model_validate(
            {"call_id": "C", "kind": "ticket", "reference": "", "action_fingerprint": "f"}
        )
