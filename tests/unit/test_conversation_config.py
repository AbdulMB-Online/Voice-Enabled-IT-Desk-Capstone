"""The file Conversation's thresholds come from (VOI-13)."""

import json
from pathlib import Path

import pytest

from deskagent.agents.conversation_config import ConversationConfigError, load_settings
from deskagent.domain.conversation.config import ConversationSettings, NameSearch

GOOD = {
    "minimum_similarity": 0.7,
    "minimum_level_similarity": 0.85,
    "minimum_alignment": 0.5,
    "ticket_prefix": "IT-",
    "minimum_ticket_digits": 4,
    "maximum_ticket_digits": 6,
    "maximum_searches": 60,
    "maximum_detail_words": 90,
    "longest_unlisted_yes": 4,
    "working_day": [8, 18],
    "filler_words": ["The"],
    "app_reply_words": ["Mute"],
    "trouble_signs": ["Keeps"],
    "reply_words": ["Sat"],
    "step_secrets": ["Your PIN"],
    "step_harmless": ["Error Code"],
}


def write(path: Path, content: object) -> Path:
    file = path / "conversation.json"
    file.write_text(json.dumps(content), encoding="utf-8")
    return file


def test_conversation_config_good_file_is_loaded_in_lower_case(tmp_path: Path) -> None:
    assert load_settings(write(tmp_path, GOOD)) == ConversationSettings(
        names=NameSearch(0.7, frozenset({"the"}), 60),
        minimum_level_similarity=0.85,
        minimum_alignment=0.5,
        ticket_prefix="IT-",
        minimum_ticket_digits=4,
        maximum_ticket_digits=6,
        maximum_detail_words=90,
        longest_unlisted_yes=4,
        working_day=(8, 18),
        app_reply_words=frozenset({"mute"}),
        trouble_signs=frozenset({"keeps"}),
        reply_words=frozenset({"the", "sat"}),
        step_secrets=frozenset({"your pin"}),
        step_harmless=frozenset({"error code"}),
    )


@pytest.mark.parametrize(
    "change",
    [
        {"minimum_similarity": 0},
        {"minimum_similarity": 1.1},
        {"filler_words": [" "]},
        {"reply_words": [""]},
        {"trouble_signs": [""]},
        {"trouble_signs": []},
        {"app_reply_words": [""]},
        {"app_reply_words": []},
        {"step_secrets": [""]},
        {"step_secrets": []},
        {"step_harmless": [""]},
        {"minimum_level_similarity": 0},
        {"minimum_alignment": 2},
        {"ticket_prefix": " "},
        {"minimum_ticket_digits": 0},
        {"maximum_ticket_digits": 3},
        {"maximum_searches": 0},
        {"maximum_detail_words": 0},
        {"longest_unlisted_yes": 0},
        {"working_day": [18, 8]},
        {"working_day": [8, 25]},
        {"unknown": 1},
    ],
)
def test_conversation_config_bad_value_is_refused(
    tmp_path: Path, change: dict[str, object]
) -> None:
    with pytest.raises(ConversationConfigError):
        load_settings(write(tmp_path, {**GOOD, **change}))


def test_conversation_config_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConversationConfigError):
        load_settings(tmp_path / "absent.json")


def test_conversation_config_shipped_file_loads() -> None:
    assert load_settings().names.maximum_searches == 40
