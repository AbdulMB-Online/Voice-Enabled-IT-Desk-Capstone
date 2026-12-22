from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from deskagent.contracts import (
    AGENT_TURN,
    CALLER_EVENT,
    DECISION,
    WRITE_ACTION,
    Contract,
    EmployeeId,
)


class Sample(Contract):
    employee_id: EmployeeId


def test_contract_unknown_field_is_refused() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        Sample.model_validate({"employee_id": "EMP-1", "colour": "blue"})


def test_contract_empty_text_is_refused() -> None:
    with pytest.raises(ValidationError, match="string_too_short"):
        Sample(employee_id=EmployeeId(""))


def test_contract_cannot_be_changed_after_it_is_made() -> None:
    sample = Sample(employee_id=EmployeeId("EMP-1"))

    with pytest.raises(ValidationError, match="frozen_instance"):
        sample.employee_id = EmployeeId("EMP-2")


def test_contract_error_does_not_show_the_value() -> None:
    with pytest.raises(ValidationError) as caught:
        Sample.model_validate({"employee_id": "EMP-1", "note": "planted-secret"})

    assert "planted-secret" not in str(caught.value)


def test_contract_adapter_can_ignore_a_field_the_service_adds() -> None:
    parsed = Sample.model_validate({"employee_id": "EMP-1", "new_field": 1}, extra="ignore")

    assert parsed == Sample(employee_id=EmployeeId("EMP-1"))


@pytest.mark.parametrize(
    "adapter",
    [AGENT_TURN, CALLER_EVENT, DECISION, WRITE_ACTION],
    ids=["turn", "event", "decision", "write"],
)
def test_contract_union_error_does_not_show_the_value(adapter: TypeAdapter[Any]) -> None:
    with pytest.raises(ValidationError) as caught:
        adapter.validate_python(
            {"type": "planted-secret", "kind": "planted-secret", "act": "planted-secret"}
        )

    assert "planted-secret" not in str(caught.value)
