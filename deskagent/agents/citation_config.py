"""Loads what each quotation is said to show, and refuses a bad file at startup."""

import json
from pathlib import Path

from pydantic import ConfigDict, Field, ValidationError

from deskagent.contracts import Contract, HandoffReason
from deskagent.domain.call.citations import CitationWording

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "config" / "citations.json"


class CitationConfigError(Exception):
    """The file cannot be used. The message is fixed, so it never echoes the file."""


class _File(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    claims: dict[str, str] = Field(min_length=1)
    handoff_rules: dict[HandoffReason, str]
    incident_claim: str = Field(min_length=1)
    article_claim: str = Field(min_length=1)


def load_citation_wording(path: Path = DEFAULT_FILE) -> CitationWording:
    try:
        read = _File.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError):
        raise CitationConfigError("the citation file cannot be read or is not valid") from None
    return CitationWording(
        claims=read.claims,
        handoff_rules=read.handoff_rules,
        incident_claim=read.incident_claim,
        article_claim=read.article_claim,
    )
