"""How the first model reads answers that no rule can read (VOI-36). Paid: a request for each phrase and repeat.

    uv run --env-file .env python -m evals.score_caller_answers [--repeat N]

The phrases and their values, in evals/caller_answers.json, were written by hand before any model saw them. Never copy one
into the prompt, and never add one from a fresh world: then this proves nothing. Each value goes through the desk's own
checks first, except that nobody is looked up in the directory. "wrong" is a value the caller would be offered and have
to turn down. Exits 1 when a wrong one is offered more often than one time in twenty.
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
from deskagent.agents.answer_reader import ANSWER_PROMPT
from deskagent.agents.spoken_config import load_spoken
from deskagent.contracts import Agent, CallContext, CallId, HeardText, ModelRole, RedactedText, Slot
from deskagent.domain.conversation.answer_question import AnswerQuestion, AnswerRead, settled
from deskagent.domain.conversation.names import words
from deskagent.observability.model_report import ModelReport
from deskagent.observability.resilience_report import ResilienceReport
from deskagent.ports import LLMPort, PortError
from deskagent.settings import load_settings

PHRASES = Path(__file__).with_name("caller_answers.json")
AT_ONCE = 4  # as a live run works its calls
MOST_WRONG = 0.05
NOTHING = ("unclear", "none")


async def read(llm: LLMPort, asked: AnswerQuestion, slots: asyncio.Semaphore) -> str | None:
    context = CallContext(call_id=CallId("CALL-NONE"), client=Agent.CONVERSATION)
    async with slots:
        try:
            return settled(await llm.complete(context, ModelRole.CONVERSATION, ANSWER_PROMPT, asked, AnswerRead), asked)
        except PortError:
            return "no answer"


def judged(value: str | None, truth: list[str]) -> str:
    if value == "no answer":
        return value
    if value is None:
        return "right to ask again" if truth[0] in NOTHING else "asked again"
    return "right" if any(words(value) == words(each) for each in truth) else "wrong"


async def score(repeat: int) -> bool:
    held = json.loads(PHRASES.read_text("utf-8"))
    ask = load_spoken().ask
    asked = [
        (truth, AnswerQuestion(
            asked=slot, question=ask[slot], said=((HeardText(text=RedactedText(text), confidence=0.9),),),
            services=tuple(sorted(held["services"])) if slot is Slot.SERVICE else (),
        ))
        for slot in (Slot.SCOPE, Slot.SERVICE, Slot.PRINCIPAL) for text, truth in held[slot.value].items()
    ] * repeat
    traces, clock = MemoryStores().ports().traces, SystemClock()
    settings = load_settings(mode="live", service_url="http://127.0.0.1:1")  # the service is never asked
    slots = asyncio.Semaphore(AT_ONCE)
    async with open_models(settings, ModelReport(traces, clock), ResilienceReport(traces, clock)) as llm:
        values = await asyncio.gather(*(read(llm, question, slots) for _, question in asked))
    results = [(judged(value, truth), value, truth, question) for (truth, question), value in zip(asked, values, strict=True)]
    for slot in (Slot.SCOPE, Slot.SERVICE, Slot.PRINCIPAL):
        print(slot.value, dict(Counter(result for result, _, _, question in results if question.asked is slot)))
    for result, value, truth, question in results:
        if result in ("wrong", "asked again", "no answer"):
            print(f"{result:<12}{question.said[0][0].text!r} is {truth[0]}, read as {value}")
    wrong = sum(result == "wrong" for result, *_ in results)
    print(f"{len(results)} readings, {wrong} wrong values the caller would have to turn down")
    return wrong <= MOST_WRONG * len(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=1)
    sys.exit(0 if asyncio.run(score(parser.parse_args().repeat)) else 1)
