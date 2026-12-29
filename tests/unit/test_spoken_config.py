"""What the desk says comes from a file, which is checked at startup (VOI-14)."""

import json
from pathlib import Path
from typing import Any

import pytest

from deskagent.agents import spoken_config
from deskagent.contracts import Slot


def test_spoken_shipped_file_has_a_question_for_every_detail() -> None:
    assert set(spoken_config.load_spoken().ask) == set(Slot)


def shipped() -> dict[str, Any]:
    content: dict[str, Any] = json.loads(spoken_config.DEFAULT_FILE.read_text(encoding="utf-8"))
    return content


def write(path: Path, content: object) -> Path:
    file = path / "spoken.json"
    file.write_text(json.dumps(content), encoding="utf-8")
    return file


def test_spoken_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(spoken_config.SpokenConfigError):
        spoken_config.load_spoken(tmp_path / "absent.json")


def without(prompt: str) -> dict[str, Any]:
    content = shipped()
    del content["ask"][prompt]
    return content


def saying(group: str, name: str, text: str) -> dict[str, Any]:
    content = shipped()
    content[group][name] = text
    return content


@pytest.mark.parametrize("content", [without("scope"), {**shipped(), "extra": "hello"}])
def test_spoken_file_with_a_prompt_missing_or_unknown_is_refused(
    tmp_path: Path, content: dict[str, Any]
) -> None:
    with pytest.raises(spoken_config.SpokenConfigError):
        spoken_config.load_spoken(write(tmp_path, content))


def test_spoken_prompt_with_a_number_of_its_own_is_refused(tmp_path: Path) -> None:
    """The guard would block it in the middle of a call."""
    content = saying("ask", "scope", "Is it more than 3 people?")

    with pytest.raises(spoken_config.SpokenConfigError):
        spoken_config.load_spoken(write(tmp_path, content))


@pytest.mark.parametrize("text", ["Is that the workspace?", "Is it {value} at {site}?"])
def test_spoken_read_back_without_exactly_its_value_is_refused(tmp_path: Path, text: str) -> None:
    with pytest.raises(spoken_config.SpokenConfigError):
        spoken_config.load_spoken(write(tmp_path, saying("read_back", "resource", text)))


def test_spoken_file_without_a_keypad_prompt_for_a_number_is_refused(tmp_path: Path) -> None:
    content = shipped()
    del content["keypad"]["ticket_ref"]

    with pytest.raises(spoken_config.SpokenConfigError):
        spoken_config.load_spoken(write(tmp_path, content))


def test_spoken_file_without_words_for_an_unknown_ticket_state_is_refused(tmp_path: Path) -> None:
    content = shipped()
    del content["ticket_status"]["other"]

    with pytest.raises(spoken_config.SpokenConfigError):
        spoken_config.load_spoken(write(tmp_path, content))


FILLER = " ".join(["word"] * 28)


@pytest.mark.parametrize(
    ("group", "name", "text"),
    [
        ("ask", "scope", " ".join(["word"] * 35)),
        ("read_back", "resource", f"{FILLER} {{value}} is that it?"),
        ("write", "request_by", f"{FILLER} {{level}} {{target}} {{time}}"),
        ("step", "give", f"{FILLER[:75]} {{step}} {{service}}"),
        ("step", "check", f"{FILLER} {{service}} and so on now ok then please"),
        ("ticket_status", "closed", f"{FILLER} {{ticket}} {{owner}} and so on now ok then"),
    ],
)
def test_spoken_prompt_that_can_reach_the_word_limit_is_refused(
    tmp_path: Path, group: str, name: str, text: str
) -> None:
    """Counted with the longest names, and with what may be said before it."""
    with pytest.raises(spoken_config.SpokenConfigError):
        spoken_config.load_spoken(write(tmp_path, saying(group, name, text)))


def test_spoken_file_without_a_read_back_for_a_detail_is_refused(tmp_path: Path) -> None:
    content = shipped()
    del content["read_back"]["scope"]

    with pytest.raises(spoken_config.SpokenConfigError):
        spoken_config.load_spoken(write(tmp_path, content))


def test_spoken_offer_of_the_app_that_is_too_long_is_refused(tmp_path: Path) -> None:
    content = {**shipped(), "app_offer": " ".join(["word"] * 40)}

    with pytest.raises(spoken_config.SpokenConfigError, match="fit its schema"):
        spoken_config.load_spoken(write(tmp_path, content))


def test_spoken_shipped_file_offers_the_app() -> None:
    assert "support app" in spoken_config.load_spoken().app_offer
