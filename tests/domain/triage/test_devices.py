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
        ("its my calder x2 laptop", "DEV-2"),
        ("the harbor one", "DEV-1"),
        ("classic", "DEV-2"),
        ("the northbay 14 on harbor", "DEV-1"),
    ],
)
def test_named_device_words_naming_one_of_two_pick_it(said: str, expected: str) -> None:
    found = named_device(said, TWO)

    assert found is not None and found.device_id == DeviceId(expected)


@pytest.mark.parametrize(
    "said",
    [
        "the grey one",
        "not the harbor one",
        "harbor or classic",
        "the northbay 140",
        "it wasnt the northbay 14",
        "anything but the northbay 14",
        "every one except the northbay 14",
        "other than the northbay 14",
        "the northbay 14 is not the one",
        "i am not using the northbay 14",
        "its not working and its not the northbay 14",
        "the northbay 14, no, the other one",
        "the northbay 14 no",
        "the northbay 14 no wait",
        "i have a northbay 14 but use another one",
        "the northbay 14, no, i mean the classic one",
        "the northbay 14 works, the classic one is broken",
        "i dont use the northbay 14",
        "i dont have the northbay 14 any more",
        "i returned the northbay 14",
        "the old northbay 14 i gave back",
        "the calder x two is fine its the calder x2",
        "the northbay 14 on classic",
    ],
)
def test_named_device_words_that_do_not_settle_on_one_pick_none(said: str) -> None:
    assert named_device(said, TWO) is None


@pytest.mark.parametrize(
    "said",
    [
        "the northbay 14, it is not working",
        "the northbay 14 but it isnt loading",
        "it is not opening on the northbay 14",
        "no its the northbay 14",
        "the northbay 14 has no sound",
        "the northbay 14 it does not work",
        "the northbay 14, it will not turn on",
    ],
)
def test_named_device_words_about_a_fault_still_name_the_laptop(said: str) -> None:
    found = named_device(said, TWO)

    assert found is not None and found.device_id == DeviceId("DEV-1")


SAME_MODEL = (device("DEV-1", "Northbay 14", "Harbor"), device("DEV-2", "Northbay 14", "Classic"))


def test_named_device_model_and_image_of_one_of_two_alike_pick_it() -> None:
    found = named_device("the northbay 14 with the classic image", SAME_MODEL)

    assert found is not None and found.device_id == DeviceId("DEV-2")


def test_named_device_a_model_both_have_picks_none() -> None:
    assert named_device("the northbay 14", SAME_MODEL) is None


@pytest.mark.parametrize("said", ["it\u2019s the northbay 14", "no sound on the northbay 14"])
def test_named_device_a_curly_apostrophe_or_a_leading_fault_still_picks(said: str) -> None:
    found = named_device(said, TWO)

    assert found is not None and found.device_id == DeviceId("DEV-1")


@pytest.mark.parametrize(
    "said",
    [
        "i am using the northbay 14",
        "i use my northbay 14",
        "this is the northbay 14",
        "that one is the northbay 14",
        "im on the northbay 14",
        "i am using the laptop with the harbor image",
        "this is on the northbay 14",
        "the northbay 14 is not working and i am using it",
        "the northbay 14 is not turning on",
    ],
)
def test_named_device_words_pointing_at_the_laptop_pick_it(said: str) -> None:
    found = named_device(said, TWO)

    assert found is not None and found.device_id == DeviceId("DEV-1")


@pytest.mark.parametrize(
    "said",
    [
        "the northbay 14 is not working and i am using this one",
        "the northbay 14 is not working and i am on my laptop",
        "the northbay 14 is not working and i have the one i am on",
        "i am using my laptop the northbay 14 is not working",
        "i am on this one the northbay 14 is not working",
    ],
)
def test_named_device_words_pointing_at_no_named_laptop_pick_none(said: str) -> None:
    assert named_device(said, TWO) is None


def test_named_device_a_device_with_no_readable_name_is_skipped() -> None:
    found = named_device("its the northbay 14", (device("DEV-3", "-", "Harbor"), *TWO))

    assert found is not None and found.device_id == DeviceId("DEV-1")
