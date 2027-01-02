"""Reads what the client's mock service recorded of a run, for the dashboard.

It opens the state file to read only. What the caller and the desk said is counted in words and
dropped: nothing of it leaves this module.
"""

import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from deskagent.observability.dashboard.records import ServiceCall, ServiceRecords


class ServiceRecordsError(Exception):
    """The message is fixed, so it never echoes the file."""


class _Held(BaseModel):
    """The client's file holds far more than is read here."""

    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)


class _Reading(_Held):
    text: str = Field(repr=False)


class _Event(_Held):
    nbest: tuple[_Reading, ...] = ()  # the likeliest reading first


class _Ticket(_Held):
    approver_id: str | None = None


_EVENTS = TypeAdapter(tuple[_Event, ...])


def read_service(state: Path) -> ServiceRecords:
    try:
        # Read only, so a wrong path is not made into an empty state file.
        address = f"{state.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(address, uri=True)) as held:
            turns = held.execute("SELECT call_id, act, words, events FROM turns").fetchall()
            writes = held.execute(
                "SELECT call_id, fields FROM writes WHERE kind = 'ticket' ORDER BY seq"
            ).fetchall()
        return _records(turns, writes)
    except (OSError, sqlite3.Error, ValidationError, json.JSONDecodeError, TypeError):
        raise ServiceRecordsError("the service's records cannot be read") from None


def _records(
    turns: list[tuple[str, str, int, str]], writes: list[tuple[str, str]]
) -> ServiceRecords:
    words: defaultdict[str, int] = defaultdict(int)
    instructed: set[str] = set()
    for call_id, act, said, events in turns:
        words[call_id] += said + _heard(events)
        if act == "instruct":
            instructed.add(call_id)
    approvers: defaultdict[str, list[str]] = defaultdict(list)
    for call_id, fields in writes:
        if approver := _Ticket.model_validate_json(fields).approver_id:
            approvers[call_id].append(approver)
    return ServiceRecords(
        tuple(
            ServiceCall(call_id, count, call_id in instructed, tuple(approvers[call_id]))
            for call_id, count in sorted(words.items())
        )
    )


def _heard(events: str) -> int:
    """The words of what the caller said. Keys pressed and silence are not words."""
    return sum(
        len(event.nbest[0].text.split()) for event in _EVENTS.validate_json(events) if event.nbest
    )
