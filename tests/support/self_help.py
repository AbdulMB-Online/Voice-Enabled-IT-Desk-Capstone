"""Self-help calls of the build set: what the caller said, and how they answer."""

from datetime import datetime
from typing import Any

from deskagent.contracts import (
    AttemptResult,
    CallFacts,
    Goal,
    GoalEnd,
    GoalResult,
    RedactedText,
    Slot,
    TryStep,
    Unresolved,
)
from support.call_agents import ScriptedConversation, detail
from support.incident_facts import CALLER_SAID, first_need
from support.triage_facts import DATASET, LABELS

IN_SCOPE = sorted(
    call_id
    for call_id, label in LABELS.items()
    if label["typology"].startswith("K") and len(DATASET["scripts"][call_id]["truth"]["needs"]) == 1
)


def facts(call_id: str) -> CallFacts:
    script, truth = DATASET["scripts"][call_id], first_need(call_id)
    call = next(found for found in DATASET["calls"] if found["call_id"] == call_id)
    need: dict[str, Any] = {
        "number": 1,
        "statement": CALLER_SAID,
        "service": detail(truth["service_id"]),
        "symptom": detail(CALLER_SAID),
        "scope": detail(truth["count"]),
    }
    return CallFacts.model_validate(
        {
            "call_id": call_id,
            "revision": 1,
            "channel": call["channel"],
            "started_at": datetime.fromisoformat(call["started_at"]),
            "employee_number": detail(DATASET["employees"][script["caller"]]["employee_number"]),
            "needs": [need],
        }
    )


class SelfHelpCaller(ScriptedConversation):
    """Also tries the article's steps, and says which laptop it is in their own words."""

    async def pursue(self, goal: Goal, facts: CallFacts) -> GoalResult:
        script, truth = DATASET["scripts"][facts.call_id], first_need(facts.call_id)
        if isinstance(goal, TryStep):
            fixes = truth["fixed"] and goal.article_id == script["fix_article"]
            attempt = AttemptResult.FIXED if fixes else AttemptResult.STILL_FAILING
            return GoalResult(end=GoalEnd.REACHED, facts=facts, attempt=attempt)
        if getattr(goal, "slot", None) is Slot.DEVICE:
            said = RedactedText(script["slots"]["device"]["say"][0][0]["text"])
            words = Unresolved(slot=Slot.DEVICE, said=said)
            return GoalResult(end=GoalEnd.UNRESOLVED, facts=facts, unresolved=words)
        return await super().pursue(goal, facts)
