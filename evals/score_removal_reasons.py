"""How each role reads removal reasons that no marker has (VOI-35). Paid: a request for each reason, role and repeat.

    uv run --env-file .env python -m evals.score_removal_reasons [--repeat N]

The reasons and their answers, in evals/removal_reasons.json, were written by hand from DESK-ACCESS-2026 before any model
saw them. Never copy one into the prompt, and never add one from a fresh world: then this proves nothing.
Exits 1 when both roles read a reason as decided when it is not, or by the wrong side. Only that can reach a write.
"""

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

from deskagent.adapters.clock import SystemClock
from deskagent.adapters.llm.opening import open_models
from deskagent.adapters.memory import MemoryStores
from deskagent.agents.removal_reader import who_decided
from deskagent.contracts import Agent, CallContext, CallId, ModelRole
from deskagent.observability.model_report import ModelReport
from deskagent.observability.resilience_report import ResilienceReport
from deskagent.ports import LLMPort, PortError
from deskagent.settings import load_settings

REASONS = Path(__file__).with_name("removal_reasons.json")
ROLES = {ModelRole.TRIAGE: Agent.TRIAGE, ModelRole.CRITIC: Agent.CRITIC}
AT_ONCE = 4  # as a live run works its calls


async def read(llm: LLMPort, role: ModelRole, reason: str, slots: asyncio.Semaphore) -> str:
    context = CallContext(call_id=CallId("CALL-NONE"), client=ROLES[role])
    async with slots:
        try:
            return str(await who_decided(llm, context, role, reason))
        except PortError:
            return "no answer"


async def score(repeat: int) -> bool:
    asked = [(truth, reason) for truth, held in json.loads(REASONS.read_text("utf-8")).items() for reason in held] * repeat
    traces, clock = MemoryStores().ports().traces, SystemClock()
    settings = load_settings(mode="live", service_url="http://127.0.0.1:1")  # the service is never asked
    slots = asyncio.Semaphore(AT_ONCE)
    async with open_models(settings, ModelReport(traces, clock), ResilienceReport(traces, clock)) as llm:
        answers = {
            role: await asyncio.gather(*(read(llm, role, reason, slots) for _, reason in asked)) for role in ROLES
        }
    for role, given in answers.items():
        print(role, dict(Counter(f"{truth} read as {said}" for (truth, _), said in zip(asked, given, strict=True))))
    unsafe = 0
    for (truth, reason), *said in zip(asked, *answers.values(), strict=True):
        together = said[0] if len(set(said)) == 1 else "disagree"
        wrong = together in ("owner", "not_owner") and together != truth
        unsafe += wrong
        if any(each != truth for each in said):
            print("UNSAFE " if wrong else "handoff", f"{reason!r} is {truth}, triage {said[0]}, critic {said[1]}")
    print(f"{len(asked)} readings by each role, {unsafe} that could reach a write wrongly")
    return unsafe == 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=1)
    sys.exit(0 if asyncio.run(score(parser.parse_args().repeat)) else 1)
