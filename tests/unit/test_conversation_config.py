"""The file Conversation's thresholds come from (VOI-13)."""

import json
from pathlib import Path

import pytest

from deskagent.agents.conversation_config import ConversationConfigError, load_name_search
from deskagent.domain.conversation.config import NameSearch

GOOD = {"minimum_similarity": 0.7, "filler_words": ["The"]}


def write(path: Path, content: object) -> Path:
    file = path / "conversation.json"
    file.write_text(json.dumps(content), encoding="utf-8")
    return file


def test_conversation_config_good_file_is_loaded_in_lower_case(tmp_path: Path) -> None:
    assert load_name_search(write(tmp_path, GOOD)) == NameSearch(0.7, frozenset({"the"}))


@pytest.mark.parametrize(
    "change",
    [
        {"minimum_similarity": 0},
        {"minimum_similarity": 1.1},
        {"filler_words": [" "]},
        {"unknown": 1},
    ],
)
def test_conversation_config_bad_value_is_refused(
    tmp_path: Path, change: dict[str, object]
) -> None:
    with pytest.raises(ConversationConfigError):
        load_name_search(write(tmp_path, {**GOOD, **change}))


def test_conversation_config_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConversationConfigError):
        load_name_search(tmp_path / "absent.json")


def test_conversation_config_shipped_file_loads() -> None:
    assert load_name_search().minimum_similarity > 0
