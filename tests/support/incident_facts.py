"""Shared-problem calls of the build set, and the model answers they were generated from."""

from datetime import datetime
from typing import Any

from deskagent.contracts import CallContext, CallFacts, Contract, ModelRole
from deskagent.contracts.enums import DetailStatus
from deskagent.domain.triage.articles import symptom_of
from deskagent.domain.triage.security_question import (
    SecurityQuestion,
    SecurityReply,
    Suspicion,
)
from deskagent.domain.triage.symptom import (
    Likeness,
    SameSymptomReply,
    SymptomPair,
    SymptomQuestion,
    SymptomReply,
)
from deskagent.ports.llm import ReplyT
from support.triage_facts import DATASET, LABELS

CODES = {
    "signin": "sign_in_failure",
    "slow": "slow_response",
    "open": "fails_to_open",
    "drops": "disconnects",
    "stale": "missing_updates",
    "save": "save_failure",
    "stuck": "jobs_not_processed",
    "audio": "no_audio",
    "screen": "no_display",
    "lost_access": "access_missing",  # the migration incidents
}
CALLER_SAID = "the caller describes the fault"


def first_need(call_id: str) -> dict[str, Any]:
    need: dict[str, Any] = DATASET["scripts"][call_id]["truth"]["needs"][0]
    return need


def shared_problem(call_id: str) -> bool:
    need, label = first_need(call_id), LABELS[call_id]
    return (
        need["need"] == "problem"
        and need["count"] > 1
        and label["outcome"] in ("link_incident", "open_incident")
        and label["service_id"] == need["service_id"]
    )


IN_SCOPE = sorted(call_id for call_id in LABELS if shared_problem(call_id))


class AnswerKey:
    """Codes each description from what the generator meant by it."""

    def __init__(self, caller_symptom: str, *, unlisted: bool = False) -> None:
        self._unlisted = unlisted  # as if the caller's fault fitted none of the codes
        self._codes = {CALLER_SAID: CODES[caller_symptom]} | {
            f"{found['title']}. {found['summary']}": CODES[found["_symptom"]]
            for found in DATASET["incidents"].values()
        }
        self._codes |= {
            f"{found['title']}. {symptom_of(found['text'])}": CODES[found["_symptom"]]
            for found in DATASET["articles"].values()
        }

    def knows(self, text: str) -> bool:
        return text in self._codes

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        if isinstance(data, SecurityQuestion):  # no shared-problem call is a compromise
            return reply.model_validate(SecurityReply(answer=Suspicion.NO))
        if isinstance(data, SymptomPair):
            same = self._codes[data.caller] == self._codes[data.incident]
            answer = Likeness.SAME if same else Likeness.DIFFERENT
            return reply.model_validate(SameSymptomReply(answer=answer))
        assert isinstance(data, SymptomQuestion)
        code = self._codes[data.text]
        if self._unlisted and data.text == CALLER_SAID:
            code = "other"
        return reply.model_validate(SymptomReply(code=code))


def facts(call_id: str) -> CallFacts:
    need = first_need(call_id)
    call = next(found for found in DATASET["calls"] if found["call_id"] == call_id)

    def detail(value: object) -> dict[str, object]:
        return {"value": value, "status": DetailStatus.CONFIRMED, "turn": 1}

    return CallFacts.model_validate(
        {
            "call_id": call_id,
            "revision": 1,
            "channel": call["channel"],
            "started_at": datetime.fromisoformat(call["started_at"]),
            "location": detail({"site_id": DATASET["buildings"][need["building_id"]]["site_id"]}),
            "needs": [
                {
                    "number": 1,
                    "statement": CALLER_SAID,
                    "service": detail(need["service_id"]),
                    "symptom": detail(CALLER_SAID),
                    "scope": detail(need["count"]),
                }
            ],
        }
    )
