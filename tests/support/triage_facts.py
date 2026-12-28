"""Builds the facts Conversation would hand Triage, from a build-set script. Tests only.

Production code never reads the scripts. A script holds what the caller will say, so this takes
only what a caller supplies (the ticket, the workspace, the level, a deadline, who they act for)
and never an outcome, a reference or an owner.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from deskagent.contracts import CallFacts, Channel
from deskagent.contracts.enums import DetailStatus

ROOT = Path(__file__).resolve().parents[2]
DATASET: dict[str, Any] = json.loads((ROOT / "data/build/dataset.json").read_text("utf-8"))
LABELS: dict[str, Any] = json.loads((ROOT / "feedback/build_labels.json").read_text("utf-8"))

WITH_DEADLINE = ("A05", "A10", "A24", "S03", "S19")  # the callers who state one
WITH_COLLEAGUES = ("A21",)
WITHOUT_NUMBER = ("S06", "S15")  # the caller does not have the ticket number
FOR_SOMEONE = ("S15",)  # a delegate who names the person instead of the ticket


@dataclass(frozen=True)
class Scripted:
    facts: CallFacts
    caller: str
    channel: Channel
    declines_note: bool


def _detail(value: object) -> dict[str, object]:
    return {"value": value, "status": DetailStatus.CONFIRMED, "turn": 1}


def _status_need(script: dict[str, Any], truth: dict[str, Any]) -> dict[str, Any]:
    typology = script["typology"]
    ticket = DATASET["tickets"][truth["ticket_ref"]]
    need: dict[str, Any] = {"number": 1, "statement": "i would like an update on my request"}
    if typology[:3] in WITH_DEADLINE:
        need["deadline"] = _detail(_stated_deadline(script))
    if typology[:3] not in WITHOUT_NUMBER:
        return {**need, "ticket_ref": _detail(truth["ticket_ref"])}
    need["statement"] = "can you check my workspace request, i do not have the number"
    need["resource"] = _detail(ticket["subject_id"])
    if typology[:3] in FOR_SOMEONE:
        number = DATASET["employees"][ticket["requester_id"]]["employee_number"]
        need["principal"] = _detail(number)
    return need


def _stated_deadline(script: dict[str, Any]) -> str:
    """The time the caller says, as the recognizer would settle on it: `1630` is 16:30."""
    digits = next(a for a in script["slots"]["deadline"]["accept"] if a.isdigit() and len(a) == 4)
    return f"{digits[:2]}:{digits[2:]}"


def _access_need(script: dict[str, Any], truth: dict[str, Any]) -> dict[str, Any]:
    need: dict[str, Any] = {
        "number": 1,
        "statement": "i would like access to a workspace",
        "resource": _detail(truth["resource_id"]),
        "access_level": _detail(truth["level"]),
    }
    if script["typology"][:3] in WITH_DEADLINE:
        need["deadline"] = _detail(_stated_deadline(script))
    if script["typology"][:3] in WITH_COLLEAGUES:  # the caller counts them in
        need["scope"] = _detail(_stated_count(script))
    return need


def _stated_count(script: dict[str, Any]) -> int:
    return int(next(a for a in script["slots"]["scope"]["accept"] if a.isdigit()))


def _number_given(script: dict[str, Any]) -> str:
    """The employee number the caller says, which in N05 is a colleague's."""
    said = script["slots"].get("employee_id", {"accept": ()})["accept"]
    number = next((form for form in said if form[0] == "e" and form[1:].isdigit()), None)
    own: str = DATASET["employees"][script["caller"]]["employee_number"]
    return number.upper() if number else own


def scripted_call(call_id: str) -> Scripted:
    script = DATASET["scripts"][call_id]
    call = next(found for found in DATASET["calls"] if found["call_id"] == call_id)
    truth = script["truth"]["needs"][0]
    need = _status_need(script, truth) if truth["need"] == "status" else _access_need(script, truth)
    number = _number_given(script)
    facts = CallFacts.model_validate(
        {
            "call_id": call_id,
            "revision": 1,
            "channel": call["channel"],
            "started_at": datetime.fromisoformat(call["started_at"]),
            "employee_number": _detail(number),
            "needs": [need],
        }
    )
    return Scripted(
        facts=facts,
        caller=script["caller"],
        channel=Channel(call["channel"]),
        declines_note=not script["consent"]["add_note"],
    )
