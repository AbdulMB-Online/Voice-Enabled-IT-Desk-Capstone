"""Loads the values the Critic's checks depend on, and refuses a bad file at startup."""

import json
from pathlib import Path
from types import MappingProxyType

from pydantic import ConfigDict, Field, ValidationError, model_validator

from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import Contract, GroupId, Token
from deskagent.domain.critic.case import WriteCase
from deskagent.domain.critic.config import CriticConfig
from deskagent.domain.triage.config import TriageConfig

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "config" / "critic.json"


class CriticConfigError(Exception):
    """The file cannot be used. The message is fixed, so it never echoes the file."""


class _File(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    identity_group: Token
    desk_group: Token
    sections: dict[WriteCase, tuple[Token, ...]] = Field(min_length=1)

    @model_validator(mode="after")
    def _every_write_has_sections(self) -> "_File":
        if any(not self.sections.get(case) for case in WriteCase):
            raise ValueError("a kind of write has no sections")
        return self


def load_critic_config(
    path: Path = DEFAULT_FILE, shared: TriageConfig | None = None
) -> CriticConfig:
    try:
        file = _File.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise CriticConfigError("the critic config file cannot be read") from None
    except ValidationError:
        raise CriticConfigError("the critic config file does not fit its schema") from None
    triage = shared or load_triage_config()
    return CriticConfig(
        open_states=triage.open_states,
        no_decision_markers=triage.no_decision_markers,
        owner_decision_markers=triage.owner_decision_markers,
        job_markers=triage.job_markers,
        access_group=triage.access_group,
        identity_group=GroupId(file.identity_group),
        desk_group=GroupId(file.desk_group),
        sections=MappingProxyType(dict(file.sections)),
    )
