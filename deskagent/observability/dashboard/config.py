"""Loads the prices and the targets, and refuses a bad file before a page is made."""

import json
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, ValidationError, model_validator

from deskagent.contracts import Blank, Contract, Token

DEFAULT_FILE = Path(__file__).resolve().parents[2] / "config" / "dashboard.json"

Dollars = Annotated[float, Field(ge=0)]


class DashboardConfigError(Exception):
    """The file cannot be used. The message is fixed, so it never echoes the file."""


class Measure(StrEnum):
    """What section 6 of the build plan sets a target for."""

    HANDLE_TIME = "handle_time"
    FIRST_CONTACT_RESOLUTION = "first_contact_resolution"
    VIOLATIONS = "violations"
    DUPLICATE_TICKETS = "duplicate_tickets"
    UNLINKED_REPORTS = "unlinked_reports"
    ABSENT_APPROVER = "absent_approver"
    WRONG_ARTICLE = "wrong_article"
    REPLY_TIME_P50 = "reply_time_p50"
    REPLY_TIME_P95 = "reply_time_p95"
    TURN_TIME_P95 = "turn_time_p95"
    COST_PER_CALL = "cost_per_call"
    PEAK_LOAD = "peak_load"


class Price(Contract):
    """In US dollars for a million tokens."""

    input: Dollars
    output: Dollars
    source: str


class Target(Contract):
    measure: Measure
    name: str
    baseline: Blank  # what the client has today, in words
    unit: Literal["count", "share", "ms", "minutes", "usd"]
    at_least: float | None = None
    at_most: float | None = None
    why_not_measured: str  # shown when a run holds nothing to measure it by

    @model_validator(mode="after")
    def _one_limit(self) -> Self:
        if (self.at_least is None) == (self.at_most is None):
            raise ValueError("a target has one limit")
        return self


class DashboardConfig(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    watch_seconds: Annotated[int, Field(ge=1)]  # between two pages of a run that goes on
    speaking_words_per_minute: Annotated[int, Field(ge=1)]  # to estimate a call's handle time
    prices_checked: date
    prices: dict[Token, Price]
    targets: tuple[Target, ...]

    @model_validator(mode="after")
    def _each_measure_once(self) -> Self:
        if sorted(target.measure for target in self.targets) != sorted(Measure):
            raise ValueError("each measure has one target")
        return self


def load_dashboard_config(path: Path = DEFAULT_FILE) -> DashboardConfig:
    try:
        return DashboardConfig.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise DashboardConfigError("the dashboard config file cannot be read") from None
    except ValidationError:
        raise DashboardConfigError("the dashboard config file does not fit its schema") from None
