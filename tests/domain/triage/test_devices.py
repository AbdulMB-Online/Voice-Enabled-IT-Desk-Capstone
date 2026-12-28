import pytest

from deskagent.contracts import Device, DeviceId
from deskagent.domain.triage.devices import named_device


def device(ref: str, model: str, image: str) -> Device:
    return Device.model_validate(
        {"device_id": ref, "owner_id": "EMP-1", "model": model, "image": image}
    )


TWO = (device("DEV-1", "Northbay 14", "Harbor"), device("DEV-2", "Calder X2", "Classic"))


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("its the northbay 14", "DEV-1"),
        ("the calder x two is fine its the calder x2", "DEV-2"),
        ("the harbor one", "DEV-1"),
        ("classic", "DEV-2"),
        ("the northbay 14 on classic", "DEV-1"),
    ],
)
def test_named_device_words_naming_one_of_two_pick_it(said: str, expected: str) -> None:
    found = named_device(said, TWO)

    assert found is not None and found.device_id == DeviceId(expected)


@pytest.mark.parametrize(
    "said", ["the grey one", "not the harbor one", "harbor or classic", "the northbay 140"]
)
def test_named_device_words_that_do_not_settle_on_one_pick_none(said: str) -> None:
    assert named_device(said, TWO) is None
