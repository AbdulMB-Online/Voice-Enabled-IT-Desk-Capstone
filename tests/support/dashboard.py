"""A run's records in small, for the dashboard."""

import re
from datetime import datetime, timedelta
from html import unescape
from typing import Any

from pydantic import BaseModel

from deskagent.contracts import CallCheckpoint, RunInfo, TraceEvent
from deskagent.observability.dashboard.records import (
    CheckerReport,
    RunRecords,
    ServiceCall,
    ServiceRecords,
)

START = datetime(2026, 3, 2, 9, 0)
MODEL = {
    "kind": "model",
    "role": "triage",
    "prompt": "symptom",
    "prompt_version": "1",
    "prompt_hash": "abc",
}


def call(name: str = "CALL-1", **changes: Any) -> CallCheckpoint:
    """A finished call that was handed off, unless the changes say otherwise."""
    entry = {
        "call_id": name,
        "outcome": "secure_handoff",
        "case_type": "incident",
        "verification": "verified_push",
        "caller_employee_id": "EMP-7777",
        "service_id": None,
        "reference": "",
        "next_owner": "Q-APP-FOLLOWUP",
        "article_id": None,
        "affected_count": None,
        "deadline": None,
        "citations": [],
        "note": "Private words about the caller",
    }
    if changes.get("verification", "verified_push") not in ("verified_push", "verified_session"):
        entry["caller_employee_id"] = ""
    return CallCheckpoint.model_validate(
        {"call_id": name, "entry": entry | changes, "closed": True}
    )


def event(
    detail: dict[str, Any], *, name: str | None = "CALL-1", at_ms: int = 0, took: int | None = None
) -> TraceEvent:
    return TraceEvent.model_validate(
        {
            "call_id": name,
            "client": "orchestrator",
            "at": START + timedelta(milliseconds=at_ms),
            "duration_ms": took,
            "detail": detail,
        }
    )


def turn(at_ms: int, took: int = 0, name: str = "CALL-1", words: int = 5) -> TraceEvent:
    return event({"kind": "turn", "act": "ask", "words": words}, name=name, at_ms=at_ms, took=took)


def answer(model: str | None = "small", name: str = "CALL-1", **more: Any) -> TraceEvent:
    return event({**MODEL, "model": model, **more}, name=name)


def report(*wrong: str, calls: tuple[str, ...] = ("CALL-1",), **violations: Any) -> CheckerReport:
    """The checker's report on these calls. Violations are given as CALL_1=["..."]."""
    by_call = {name.replace("_", "-"): held for name, held in violations.items()}
    return CheckerReport.model_validate(
        {
            "unattributed_violations": 0,
            "per_call": [
                {
                    "call_id": name,
                    "checks": {"outcome": name not in wrong},
                    "violations": by_call.get(name, []),
                }
                for name in calls
            ],
        }
    )


def checked(name: str = "CALL-1", **held: Any) -> CheckerReport:
    """The checker's report on one call, with what it compared: facts and writes."""
    per_call = {"call_id": name, "checks": {"outcome": True}, "violations": []} | held
    return CheckerReport.model_validate({"unattributed_violations": 0, "per_call": [per_call]})


def served(
    name: str = "CALL-1",
    *,
    words: int = 100,
    instructed: bool = False,
    approvers: tuple[str, ...] = (),
) -> ServiceCall:
    """What the service recorded of one call."""
    return ServiceCall(name, words, instructed, approvers)


def service(*calls: ServiceCall) -> ServiceRecords:
    return ServiceRecords(calls)


def run(*held: BaseModel, mode: str = "live", **more: Any) -> RunRecords:
    return RunRecords(
        info=RunInfo(service_url="http://127.0.0.1:1/", mode=mode, stand_ins=()),
        calls=tuple(each for each in held if isinstance(each, CallCheckpoint)),
        events=tuple(each for each in held if isinstance(each, TraceEvent)),
        **more,
    )


def words(page: str) -> str:
    """What a reader sees: the page without its tags and styles."""
    body = re.sub(r"<(style|title)>.*?</\1>", " ", page, flags=re.S)
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", body)).split())
