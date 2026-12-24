"""The numbers behind retries and the breaker are settings, checked at startup."""

from typing import Any

import pytest
from pydantic import ValidationError

from deskagent.settings import (
    BackoffSettings,
    BreakerSettings,
    ReadSettings,
    load_settings,
)

URL = "http://127.0.0.1:8770"
BREAKER: dict[str, Any] = {
    "failures_in_a_row": 5,
    "window": 20,
    "failure_rate": 0.5,
    "open_seconds": 30,
    "wait_for_recovery_seconds": 300,
}


def test_shipped_config_gives_a_read_three_attempts_within_twelve_seconds() -> None:
    reads = load_settings(mode="offline", service_url=URL).service.reads

    assert reads == ReadSettings(
        attempts=3,
        deadline_seconds=12,
        backoff=BackoffSettings(base_seconds=0.1, cap_seconds=1),
    )


def test_shipped_config_waits_a_little_longer_before_a_resend() -> None:
    resend = load_settings(mode="offline", service_url=URL).service.resend

    assert resend == BackoffSettings(base_seconds=0.25, cap_seconds=2)


def test_shipped_config_has_the_build_plan_breaker() -> None:
    breaker = load_settings(mode="offline", service_url=URL).service.breaker

    assert breaker == BreakerSettings(**BREAKER)


def test_backoff_refuses_a_cap_below_its_base() -> None:
    with pytest.raises(ValidationError):
        BackoffSettings(base_seconds=2, cap_seconds=1)


@pytest.mark.parametrize("rate", [0, 1.01, -0.5])
def test_breaker_refuses_a_failure_rate_that_is_not_a_share(rate: float) -> None:
    with pytest.raises(ValidationError):
        BreakerSettings(**{**BREAKER, "failure_rate": rate})


@pytest.mark.parametrize(
    "name", ["failures_in_a_row", "window", "open_seconds", "wait_for_recovery_seconds"]
)
def test_breaker_refuses_a_number_that_is_not_positive(name: str) -> None:
    with pytest.raises(ValidationError):
        BreakerSettings(**{**BREAKER, name: 0})


def test_read_settings_refuse_no_attempts() -> None:
    with pytest.raises(ValidationError):
        ReadSettings(
            attempts=0, deadline_seconds=12, backoff=BackoffSettings(base_seconds=1, cap_seconds=1)
        )
