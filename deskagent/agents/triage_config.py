"""Loads the values Triage's decisions depend on, and refuses a bad file at startup."""

import json
from pathlib import Path

from pydantic import ConfigDict, Field, ValidationError, field_validator

from deskagent.contracts import Contract, GroupId, Token
from deskagent.domain.triage.config import TriageConfig

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "config" / "triage.json"


class TriageConfigError(Exception):
    """The file cannot be used. The message is fixed, so it never echoes the file."""


class _File(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    open_states: frozenset[str] = Field(min_length=1)
    no_decision_markers: frozenset[str] = Field(min_length=1)
    owner_decision_markers: frozenset[str] = Field(min_length=1)
    status_words: frozenset[str]
    access_words: frozenset[str]
    access_group: str
    symptom_codes: frozenset[Token] = Field(min_length=1)

    @field_validator("access_group")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("blank")
        return value

    @field_validator("no_decision_markers", "owner_decision_markers")
    @classmethod
    def _none_blank(cls, values: frozenset[str]) -> frozenset[str]:
        if any(not value.strip() for value in values):
            raise ValueError("blank")
        return values


def load_triage_config(path: Path = DEFAULT_FILE) -> TriageConfig:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        file = _File.model_validate(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise TriageConfigError("the triage config file cannot be read") from None
    except ValidationError:
        raise TriageConfigError("the triage config file does not fit its schema") from None
    return TriageConfig(
        open_states=file.open_states,
        no_decision_markers=frozenset(m.lower() for m in file.no_decision_markers),
        owner_decision_markers=frozenset(m.lower() for m in file.owner_decision_markers),
        status_words=frozenset(word.lower() for word in file.status_words),
        access_words=frozenset(word.lower() for word in file.access_words),
        access_group=GroupId(file.access_group),
        symptom_codes=file.symptom_codes,
    )
