import pytest
from pydantic import ValidationError

from deskagent.contracts import Device, TicketRouting

DEVICE = {"device_id": "DEV-1", "owner_id": "EMP-1", "model": "Vale 14", "image": "Harbor"}


def test_service_record_ignores_a_field_we_do_not_model() -> None:
    assert Device.model_validate({**DEVICE, "added_later": "x"}) == Device.model_validate(DEVICE)


def test_service_record_without_a_needed_field_is_refused() -> None:
    with pytest.raises(ValidationError):
        TicketRouting.model_validate({"ticket_ref": "IT-1"})


def test_service_record_cannot_be_changed() -> None:
    device = Device.model_validate(DEVICE)

    with pytest.raises(ValidationError):
        device.image = "Classic"


def test_service_record_error_does_not_show_the_value() -> None:
    with pytest.raises(ValidationError) as caught:
        Device.model_validate({**DEVICE, "owner_id": ["planted-secret"]})

    assert "planted-secret" not in str(caught.value)
