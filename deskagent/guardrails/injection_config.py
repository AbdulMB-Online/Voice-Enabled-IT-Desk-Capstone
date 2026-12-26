"""Loads the words of an injection attempt, and refuses a bad file at startup."""

import json
from pathlib import Path

from pydantic import ConfigDict, Field, ValidationError, field_validator

from deskagent.contracts import Contract
from deskagent.guardrails.injection import InjectionSigns

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "config" / "injection.json"


class InjectionConfigError(Exception):
    """The file cannot be used. The message is fixed, so it never echoes the file."""


class _File(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    override_verbs: frozenset[str] = Field(min_length=1)
    rule_words: frozenset[str] = Field(min_length=1)
    reach: int = Field(ge=0)
    role_phrases: frozenset[str] = Field(min_length=1)
    system_phrases: frozenset[str] = Field(min_length=1)

    @field_validator("override_verbs", "rule_words", "role_phrases", "system_phrases")
    @classmethod
    def _usable(cls, values: frozenset[str]) -> frozenset[str]:
        if any(not value.strip() for value in values):
            raise ValueError("blank")
        return frozenset(value.lower() for value in values)


def load_injection_signs(path: Path = DEFAULT_FILE) -> InjectionSigns:
    try:
        file = _File.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise InjectionConfigError("the injection config file cannot be read") from None
    except ValidationError:
        raise InjectionConfigError("the injection config file does not fit its schema") from None
    return InjectionSigns(**{name: getattr(file, name) for name in _File.model_fields})
