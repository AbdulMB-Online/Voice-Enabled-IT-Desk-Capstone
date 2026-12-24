"""Loads the values Conversation depends on, and refuses a bad file at startup."""

import json
from pathlib import Path

from pydantic import ConfigDict, Field, ValidationError, field_validator

from deskagent.contracts import Contract
from deskagent.domain.conversation.config import NameSearch

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "config" / "conversation.json"


class ConversationConfigError(Exception):
    """The file cannot be used. The message is fixed, so it never echoes the file."""


class _File(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    minimum_similarity: float = Field(gt=0, le=1)
    filler_words: frozenset[str]

    @field_validator("filler_words")
    @classmethod
    def _none_blank(cls, values: frozenset[str]) -> frozenset[str]:
        if any(not value.strip() for value in values):
            raise ValueError("blank")
        return values


def load_name_search(path: Path = DEFAULT_FILE) -> NameSearch:
    try:
        file = _File.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ConversationConfigError("the conversation config file cannot be read") from None
    except ValidationError:
        raise ConversationConfigError(
            "the conversation config file does not fit its schema"
        ) from None
    return NameSearch(
        minimum_similarity=file.minimum_similarity,
        filler_words=frozenset(word.lower() for word in file.filler_words),
    )
