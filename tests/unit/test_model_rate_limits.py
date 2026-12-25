"""How long a provider's 429 asks us to wait, in each form HTTP allows."""

from datetime import UTC, datetime

import pytest

from deskagent.adapters.llm.cloud import failure_for
from deskagent.adapters.llm.provider import RateLimited

NOW = datetime(2026, 7, 13, 9, 0, tzinfo=UTC)
AT_NINE = "Mon, 13 Jul 2026 09:00:00 GMT"
LATER = "Mon, 13 Jul 2026 09:00:20 GMT"


def wait_from(**headers: str) -> float | None:
    named = {name.replace("_", "-"): value for name, value in headers.items()}
    limited = failure_for(429, named, now=lambda: NOW)
    assert isinstance(limited, RateLimited)
    return limited.retry_after


def test_rate_limit_date_becomes_the_seconds_until_then() -> None:
    assert wait_from(retry_after=LATER) == 20


def test_rate_limit_date_is_measured_on_the_providers_own_clock() -> None:
    assert wait_from(retry_after=LATER, date="Mon, 13 Jul 2026 09:00:15 GMT") == 5


def test_rate_limit_broken_provider_clock_falls_back_to_ours() -> None:
    assert wait_from(retry_after=LATER, date="yesterday") == 20


def test_rate_limit_date_without_a_time_zone_is_utc() -> None:
    assert wait_from(retry_after="Mon, 13 Jul 2026 09:00:20 -0000") == 20


@pytest.mark.parametrize("date", ["Mon, 13 Jul 2026 08:59:00 GMT", AT_NINE])
def test_rate_limit_date_already_past_asks_for_no_wait(date: str) -> None:
    assert wait_from(retry_after=date) == 0


@pytest.mark.parametrize("text", ["", "soon", "nan", "inf", "-3", "Mon, 99 Jul 2026 09:00:00 GMT"])
def test_rate_limit_time_we_cannot_read_is_none(text: str) -> None:
    assert wait_from(retry_after=text) is None
