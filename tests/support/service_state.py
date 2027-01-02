"""A mock service's state file in small, with the columns the dashboard reads."""

import json
import sqlite3
from pathlib import Path
from typing import Any

HEARD = [{"type": "speech", "nbest": [{"text": "i need read only access"}, {"text": "other"}]}]
ACCESS = {"type": "request", "approver_id": "EMP-1", "summary": "Private words"}


def state_file(folder: Path, call_id: str = "CALL-1") -> Path:
    """A call of an opening, one question of three words, one step, and one access request."""
    path = folder / "state.sqlite"
    turns: list[tuple[str, str, int, list[dict[str, Any]]]] = [
        ("start", "", 0, HEARD),
        ("ask", "Which access level?", 3, [{"type": "dtmf", "digits": "12"}]),
        ("instruct", "Restart it.", 2, [{"type": "hangup"}]),
    ]
    with sqlite3.connect(path) as held:
        held.execute("CREATE TABLE turns(seq INTEGER PRIMARY KEY, call_id, act, words, events)")
        held.execute("CREATE TABLE writes(seq INTEGER PRIMARY KEY, call_id, kind, fields)")
        for act, _, count, events in turns:
            held.execute(
                "INSERT INTO turns(call_id, act, words, events) VALUES(?,?,?,?)",
                (call_id, act, count, json.dumps(events)),
            )
        held.execute(
            "INSERT INTO writes(call_id, kind, fields) VALUES(?,?,?)",
            (call_id, "ticket", json.dumps(ACCESS)),
        )
    held.close()
    return path
