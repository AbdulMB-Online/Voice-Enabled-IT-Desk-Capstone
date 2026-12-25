"""Screening looks at every text in the data, wherever it is."""

import pytest

from deskagent.adapters.llm.requests import screen_values
from deskagent.guardrails.model_input import SecretNotIsolated

LEAK = "my password is Falcon88."
CLEAN = "my password is [withheld]."


def test_screen_values_reaches_text_inside_lists_and_objects() -> None:
    held = {"a": [LEAK, {"b": LEAK}], "n": 4, "none": None, "yes": True}

    assert screen_values(held) == {"a": [CLEAN, {"b": CLEAN}], "n": 4, "none": None, "yes": True}


def test_screen_values_secret_in_a_name_is_refused() -> None:
    with pytest.raises(SecretNotIsolated):
        screen_values({LEAK: "x"})
