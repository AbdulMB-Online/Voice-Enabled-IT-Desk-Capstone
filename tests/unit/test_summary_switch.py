"""The model draft of a call summary is off unless the settings turn it on."""

from deskagent.adapters.fake import ScriptedLLM
from deskagent.agents.summary import SummaryWriter
from deskagent.bootstrap import summary_drafter
from deskagent.settings import load_settings

URL = "http://127.0.0.1:8770"


def test_model_summary_as_shipped_is_off() -> None:
    assert load_settings(mode="offline", service_url=URL).calls.model_summary is False


def test_summary_drafter_with_the_switch_off_is_none() -> None:
    calls = load_settings(mode="offline", service_url=URL).calls

    assert summary_drafter(calls, ScriptedLLM()) is None


def test_summary_drafter_with_the_switch_on_is_the_model_writer() -> None:
    calls = load_settings(mode="offline", service_url=URL).calls
    on = calls.model_copy(update={"model_summary": True})

    assert isinstance(summary_drafter(on, ScriptedLLM()), SummaryWriter)
