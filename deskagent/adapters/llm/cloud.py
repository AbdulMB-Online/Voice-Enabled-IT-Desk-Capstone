"""What both clouds share: the HTTP client, quiet vendor logs, and what a status code means."""

import logging
import math
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx2

from deskagent.adapters.llm.provider import (
    Misconfigured,
    ModelTimedOut,
    ModelUnreachable,
    ProviderFailure,
    RateLimited,
)

# At DEBUG these print whole requests, with the key and what the caller said.
_VENDOR_LOGS = (
    "anthropic",
    "boto3",
    "botocore",
    "httpcore2",
    "httpx2",
    "openai",
    "urllib3",
)


def cloud_http() -> httpx2.AsyncClient:
    """It follows no redirect, so a key goes only to the address in the settings.

    It does use the machine's proxy and certificates, which a company network may need.
    """
    quiet_vendor_logs()
    return httpx2.AsyncClient(follow_redirects=False)


def quiet_vendor_logs() -> None:
    for name in _VENDOR_LOGS:
        logging.getLogger(name).setLevel(logging.WARNING)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def failure_for(
    status: int, headers: Mapping[str, str], *, now: Callable[[], datetime] = _utc_now
) -> ProviderFailure:
    if status == 429:
        return RateLimited(_retry_after(headers, now))
    if status == 408:
        return ModelTimedOut()
    if status >= 500:
        return ModelUnreachable()
    return Misconfigured()


def _retry_after(headers: Mapping[str, str], now: Callable[[], datetime]) -> float | None:
    """In seconds. Azure also gives it in milliseconds, which is more exact.

    HTTP allows a date too. It is measured from the reply's own date when there is one, so a
    difference between the two clocks does not matter.
    """
    for name, per_second in (("retry-after-ms", 1000), ("retry-after", 1)):
        try:
            seconds = float(headers.get(name, "")) / per_second
        except ValueError:
            continue
        if math.isfinite(seconds) and seconds >= 0:
            return seconds
    until = _date(headers.get("retry-after", ""))
    if until is None:
        return None
    return max(0.0, (until - (_date(headers.get("date", "")) or now())).total_seconds())


def _date(text: str) -> datetime | None:
    try:
        date = parsedate_to_datetime(text)
    except (ValueError, OverflowError):
        return None
    return date if date.tzinfo is not None else date.replace(tzinfo=UTC)
