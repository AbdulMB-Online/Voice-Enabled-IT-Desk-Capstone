"""Comparing faults across calls is on unless the settings turn it off (VOI-25)."""

import pytest

from deskagent.adapters.fake import ScriptedLLM
from deskagent.agents.symptom_sorter import SymptomSorter
from deskagent.bootstrap import symptom_sorter
from deskagent.settings import SignalSettings, load_settings

URL = "http://127.0.0.1:8770"


def shipped() -> SignalSettings:
    return load_settings(mode="offline", service_url=URL).signals


def test_signals_as_shipped_are_advisory_for_two_calls_in_four_hours() -> None:
    assert shipped() == SignalSettings(mode="advisory", window_hours=4, minimum_calls=2)


@pytest.mark.parametrize(("mode", "expected"), [("off", type(None)), ("advisory", SymptomSorter)])
def test_symptom_sorter_is_made_only_when_signals_are_on(mode: str, expected: type) -> None:
    signals = shipped().model_copy(update={"mode": mode})

    assert type(symptom_sorter(signals, ScriptedLLM())) is expected
