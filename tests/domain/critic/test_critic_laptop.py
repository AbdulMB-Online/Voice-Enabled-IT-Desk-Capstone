"""Which of the requester's laptops their words mean, as the Critic reads them (VOI-23)."""

import pytest
from support.critic import laptop

from deskagent.domain.critic.laptop import laptop_named

TWO = (laptop("Harbor", "Vale 14", "DEV-1"), laptop("Classic", "Ridge 13", "DEV-2"))


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("its the vale 14", "DEV-1"),
        ("no its the vale 14", "DEV-1"),
        ("nope the ridge 13", "DEV-2"),
        ("ridge 13 classic", "DEV-2"),
        ("the harbor one", "DEV-1"),
        ("the vale 14, it is not working", "DEV-1"),
        ("the vale 14 has no sound", "DEV-1"),
        ("um its my vale 14 laptop", "DEV-1"),
        ("the vale 14 it does not work", "DEV-1"),
        ("the vale 14, it will not turn on", "DEV-1"),
    ],
)
def test_laptop_named_words_about_one_of_them_pick_it(said: str, expected: str) -> None:
    found = laptop_named(said, TWO)

    assert found is not None and found.device_id == expected


@pytest.mark.parametrize(
    "said",
    [
        "the grey one",
        "vale 14 or ridge 13",
        "the vale 140",
        "not the vale 14",
        "it wasnt the vale 14",
        "anything but the vale 14",
        "other than the vale 14",
        "the vale 14, no, the other one",
        "the vale 14 no",
        "the vale 14 no wait",
        "i have a vale 14 but use another one",
        "the vale 14, no, i mean the classic one",
        "the vale 14 works, the classic one is broken",
        "i dont use the vale 14",
        "i dont have the vale 14 any more",
        "i returned the vale 14",
        "the old vale 14 i gave back",
        "vale 14 on classic",
    ],
)
def test_laptop_named_words_that_do_not_settle_on_one_pick_none(said: str) -> None:
    assert laptop_named(said, TWO) is None


SAME_MODEL = (laptop("Harbor", "Vale 14", "DEV-1"), laptop("Classic", "Vale 14", "DEV-2"))


def test_laptop_named_model_and_image_of_one_of_two_alike_pick_it() -> None:
    found = laptop_named("the vale 14 with the classic image", SAME_MODEL)

    assert found is not None and found.device_id == "DEV-2"


def test_laptop_named_a_model_both_have_picks_none() -> None:
    assert laptop_named("the vale 14", SAME_MODEL) is None


@pytest.mark.parametrize("said", ["it\u2019s the vale 14", "no sound on the vale 14"])
def test_laptop_named_a_curly_apostrophe_or_a_leading_fault_still_picks(said: str) -> None:
    found = laptop_named(said, TWO)

    assert found is not None and found.device_id == "DEV-1"


@pytest.mark.parametrize(
    "said",
    [
        "i am using the vale 14",
        "i use my vale 14",
        "this is the vale 14",
        "that one is the vale 14",
        "im on the vale 14",
        "i am using the laptop with the harbor image",
        "this is on the vale 14",
        "the vale 14 is not working and i am using it",
        "the vale 14 is not turning on",
    ],
)
def test_laptop_named_words_pointing_at_the_laptop_pick_it(said: str) -> None:
    found = laptop_named(said, TWO)

    assert found is not None and found.device_id == "DEV-1"


@pytest.mark.parametrize(
    "said",
    [
        "the vale 14 is not working and i am using this one",
        "the vale 14 is not working and i am on my laptop",
        "the vale 14 is not working and i have the one i am on",
        "i am using my laptop the vale 14 is not working",
        "i am on this one the vale 14 is not working",
    ],
)
def test_laptop_named_words_pointing_at_no_named_laptop_pick_none(said: str) -> None:
    assert laptop_named(said, TWO) is None


def test_laptop_named_a_device_with_no_readable_name_is_skipped() -> None:
    found = laptop_named("its the vale 14", (laptop("Harbor", "-", "DEV-3"), *TWO))

    assert found is not None and found.device_id == "DEV-1"
