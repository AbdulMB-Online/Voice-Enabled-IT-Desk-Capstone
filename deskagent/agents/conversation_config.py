"""Loads the values Conversation depends on, and refuses a bad file at startup."""

import json
from pathlib import Path
from typing import Self

from pydantic import ConfigDict, Field, ValidationError, field_validator, model_validator

from deskagent.contracts import Contract
from deskagent.domain.conversation.config import ConversationSettings, NameSearch

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "config" / "conversation.json"


class ConversationConfigError(Exception):
    """The file cannot be used. The message is fixed, so it never echoes the file."""


class _File(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    minimum_similarity: float = Field(gt=0, le=1)
    minimum_level_similarity: float = Field(gt=0, le=1)
    minimum_alignment: float = Field(gt=0, le=1)
    ticket_prefix: str
    minimum_ticket_digits: int = Field(ge=1)
    maximum_ticket_digits: int
    maximum_searches: int = Field(ge=1)
    maximum_detail_words: int = Field(ge=1)
    longest_unlisted_yes: int = Field(ge=1)
    working_day: tuple[int, int]
    filler_words: frozenset[str]
    app_reply_words: frozenset[str] = Field(min_length=1)
    trouble_signs: frozenset[str] = Field(min_length=1)
    reply_words: frozenset[str]
    step_secrets: frozenset[str] = Field(min_length=1)
    step_harmless: frozenset[str]

    @field_validator("ticket_prefix")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("blank")
        return value

    @field_validator(
        "filler_words",
        "app_reply_words",
        "trouble_signs",
        "reply_words",
        "step_secrets",
        "step_harmless",
    )
    @classmethod
    def _none_blank(cls, values: frozenset[str]) -> frozenset[str]:
        if any(not value.strip() for value in values):
            raise ValueError("blank")
        return values

    @model_validator(mode="after")
    def _digits_in_order(self) -> Self:
        if self.maximum_ticket_digits < self.minimum_ticket_digits:
            raise ValueError("more digits at least than at most")
        return self

    @model_validator(mode="after")
    def _a_working_day(self) -> Self:
        first, last = self.working_day
        if not 0 <= first < last <= 23:
            raise ValueError("the working day must start before it ends, within one day")
        return self


def load_settings(path: Path = DEFAULT_FILE) -> ConversationSettings:
    try:
        file = _File.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ConversationConfigError("the conversation config file cannot be read") from None
    except ValidationError:
        raise ConversationConfigError(
            "the conversation config file does not fit its schema"
        ) from None
    filler = frozenset(word.lower() for word in file.filler_words)
    return ConversationSettings(
        names=NameSearch(
            minimum_similarity=file.minimum_similarity,
            filler_words=filler,
            maximum_searches=file.maximum_searches,
        ),
        minimum_level_similarity=file.minimum_level_similarity,
        minimum_alignment=file.minimum_alignment,
        ticket_prefix=file.ticket_prefix,
        minimum_ticket_digits=file.minimum_ticket_digits,
        maximum_ticket_digits=file.maximum_ticket_digits,
        maximum_detail_words=file.maximum_detail_words,
        longest_unlisted_yes=file.longest_unlisted_yes,
        working_day=file.working_day,
        app_reply_words=frozenset(word.lower() for word in file.app_reply_words),
        trouble_signs=frozenset(sign.lower() for sign in file.trouble_signs),
        reply_words=filler | {word.lower() for word in file.reply_words},
        step_secrets=frozenset(secret.lower() for secret in file.step_secrets),
        step_harmless=frozenset(phrase.lower() for phrase in file.step_harmless),
    )
