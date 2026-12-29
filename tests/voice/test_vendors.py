"""How each speech vendor is set up. Nothing is sent to one (VOI-12)."""

from collections.abc import Callable
from typing import Any

import pytest
from support.models_config import URL

from deskagent.adapters.voice.vendors import Vendor, vendors
from deskagent.settings import Mode, load_settings

KEYS = {
    "DESK_VOICE__DEEPGRAM__API_KEY": "deepgram-key-for-tests",
    "DESK_VOICE__AZURE__API_KEY": "speech-key-for-tests",
    "DESK_VOICE__AZURE__REGION": "eastus",
}


@pytest.fixture
def build(monkeypatch: pytest.MonkeyPatch) -> Callable[..., tuple[Vendor, ...]]:
    def start(**changes: str) -> tuple[Vendor, ...]:
        for name, value in {**KEYS, **changes}.items():
            monkeypatch.setenv(name, value)
        return vendors(load_settings(mode=Mode.OFFLINE, service_url=URL).voice)

    return start


Build = Callable[..., tuple[Vendor, ...]]


def test_vendors_are_used_in_the_order_of_the_settings(build: Build) -> None:
    built = build(DESK_VOICE__VENDORS='["azure", "deepgram"]')

    assert [vendor.name for vendor in built] == ["azure", "deepgram"]


@pytest.mark.parametrize("part", ["listen", "speak"])
def test_deepgram_may_not_train_on_a_call(build: Build, part: str) -> None:
    service: Any = getattr(build()[0], part)

    assert service._mip_opt_out is True


def test_deepgram_is_told_the_names_to_expect(build: Build) -> None:
    hints = build()[0].hints

    assert hints is not None and hints(["Marlow Quay"]).given_fields() == {
        "keyterm": ["Marlow Quay"]
    }


def test_azure_takes_no_names(build: Build) -> None:
    assert build()[1].hints is None
