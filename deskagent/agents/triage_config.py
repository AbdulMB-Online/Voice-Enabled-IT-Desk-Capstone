"""Loads the values Triage's decisions depend on, and refuses a bad file at startup."""

import json
from pathlib import Path
from typing import Self

from pydantic import ConfigDict, Field, ValidationError, field_validator, model_validator

from deskagent.contracts import Contract, GroupId, Token
from deskagent.domain.triage.config import TriageConfig
from deskagent.domain.triage.security import SecuritySigns

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "config" / "triage.json"


class TriageConfigError(Exception):
    """The file cannot be used. The message is fixed, so it never echoes the file."""


class _Security(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    secrets: frozenset[str] = Field(min_length=1)
    fault_words: frozenset[str]
    handed_over: frozenset[str] = Field(min_length=1)
    typed_in: frozenset[str]
    suspicious: frozenset[str]
    destinations: frozenset[str]
    negations: frozenset[str]
    not_handed_over_before: frozenset[str]
    not_a_verb_after: frozenset[str]
    regrets: frozenset[str]
    holders: frozenset[str]
    passives: frozenset[str]
    referring: frozenset[str]
    offer_openings: frozenset[str]
    offers: frozenset[str]
    offer_fillers: frozenset[str]
    offer_endings: frozenset[str]
    clause_ends: frozenset[str]
    prompts: frozenset[str] = Field(min_length=1)
    sign_in_words: frozenset[str] = Field(min_length=1)
    sign_in_prompts: frozenset[str]
    unexpected: frozenset[str] = Field(min_length=1)
    impersonation_leads: frozenset[str] = Field(min_length=1)
    claim_leads: frozenset[str] = Field(min_length=1)
    it_names: frozenset[str] = Field(min_length=1)
    it_teams: frozenset[str]
    contact_words: frozenset[str]
    contacted: frozenset[str]
    reset_targets: frozenset[str] = Field(min_length=1)
    reset_requests: frozenset[str] = Field(min_length=1)
    resets_unwanted: frozenset[str]
    reset_fillers: frozenset[str]
    resets_done: frozenset[str]
    reset_questions: frozenset[str]
    resets_failed: frozenset[str]
    reset_follow_ups: frozenset[str]

    @field_validator("*")
    @classmethod
    def _none_blank(cls, values: frozenset[str]) -> frozenset[str]:
        if any(not value.strip() for value in values):
            raise ValueError("blank")
        return frozenset(value.lower() for value in values)

    def signs(self) -> SecuritySigns:
        return SecuritySigns(**{name: getattr(self, name) for name in type(self).model_fields})


class _File(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    open_states: frozenset[str] = Field(min_length=1)
    no_decision_markers: frozenset[str] = Field(min_length=1)
    owner_decision_markers: frozenset[str] = Field(min_length=1)
    job_markers: frozenset[str]
    status_words: frozenset[str]
    access_words: frozenset[str]
    own_ticket_phrases: frozenset[str]
    workspace_words: frozenset[str] = Field(min_length=1)
    permission_words: frozenset[str] = Field(min_length=1)
    access_group: str
    iam_group: str
    desk_group: str
    symptom_codes: frozenset[Token] = Field(min_length=1)
    codes_not_compared: frozenset[Token]
    security: _Security

    @model_validator(mode="after")
    def _only_listed_codes_are_left_out(self) -> Self:
        if not self.codes_not_compared <= self.symptom_codes:
            raise ValueError("a code that is not compared must be a listed code")
        return self

    @field_validator("access_group", "iam_group", "desk_group")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("blank")
        return value

    @field_validator("no_decision_markers", "owner_decision_markers", "job_markers")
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
        job_markers=frozenset(m.lower() for m in file.job_markers),
        status_words=frozenset(word.lower() for word in file.status_words),
        access_words=frozenset(word.lower() for word in file.access_words),
        own_ticket_phrases=frozenset(" ".join(p.lower().split()) for p in file.own_ticket_phrases),
        workspace_words=frozenset(word.lower() for word in file.workspace_words),
        permission_words=frozenset(word.lower() for word in file.permission_words),
        access_group=GroupId(file.access_group),
        iam_group=GroupId(file.iam_group),
        desk_group=GroupId(file.desk_group),
        symptom_codes=file.symptom_codes,
        codes_not_compared=file.codes_not_compared,
        security=file.security.signs(),
    )
