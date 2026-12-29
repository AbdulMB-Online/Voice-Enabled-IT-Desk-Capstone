"""Has a model write the call summary, and uses it only when every sentence rests on the log.

The model is given numbered lines built by code, never the transcript. None is returned for a
draft that fails a check or a model that cannot be reached, and the template then stands.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from re import Pattern

from pydantic import ConfigDict, ValidationError

from deskagent.contracts import Agent, CallContext, CallId, Contract, ModelRole
from deskagent.domain.call.summary import LogLine
from deskagent.guardrails.model_input import SecretNotIsolated, screen_model_input
from deskagent.guardrails.numbers import number_groups
from deskagent.ports import LLMPort, PortError

SUMMARY_PROMPT = "summary"
DEFAULT_FILE = Path(__file__).resolve().parents[1] / "config" / "summary.json"

_ID = re.compile(r"\b[A-Z]{1,5}(?:-[A-Z0-9]+)+\b")


class SummaryData(Contract):
    lines: tuple[LogLine, ...]


class SummarySentence(Contract):
    text: str
    steps: tuple[int, ...]  # the lines it rests on


class SummaryReply(Contract):
    sentences: tuple[SummarySentence, ...]


class SummaryConfigError(Exception):
    """The file cannot be used. The message is fixed, so it never echoes the file."""


class SummaryConfig(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    min_chars: int
    max_chars: int
    allowed: tuple[Pattern[str], ...]  # true sentences that a forbidden pattern would catch
    forbidden: tuple[Pattern[str], ...]  # claims of something the desk never does


def load_summary_config(path: Path = DEFAULT_FILE) -> SummaryConfig:
    try:
        return SummaryConfig.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError):
        raise SummaryConfigError("the summary file cannot be read or is not valid") from None


@dataclass(frozen=True)
class SummaryWriter:
    llm: LLMPort
    config: SummaryConfig

    async def draft(self, call_id: CallId, lines: tuple[LogLine, ...]) -> str | None:
        if not lines:
            return None
        context = CallContext(call_id=call_id, client=Agent.TICKET)
        try:
            reply = await self.llm.complete(
                context,
                ModelRole.SUMMARY,
                SUMMARY_PROMPT,
                SummaryData(lines=lines),
                SummaryReply,
            )
        except PortError:
            return None
        return accepted(reply, lines, self.config)


def accepted(reply: SummaryReply, lines: tuple[LogLine, ...], config: SummaryConfig) -> str | None:
    """The whole draft, or nothing: one bad sentence means the rest cannot be trusted either."""
    held = {line.number: line.text for line in lines}
    if not all(_rests_on(sentence, held, config) for sentence in reply.sentences):
        return None
    text = " ".join(sentence.text.strip() for sentence in reply.sentences)
    return text if config.min_chars <= len(text) <= config.max_chars else None


def _rests_on(sentence: SummarySentence, held: dict[int, str], config: SummaryConfig) -> bool:
    """Its lines exist, and it names no ID or number that they do not."""
    if not sentence.steps or not set(sentence.steps) <= held.keys():
        return False
    said = sentence.text
    cited = " ".join(held[number] for number in sentence.steps)
    return (
        not _claims_too_much(said, config)
        and set(_ID.findall(said)) <= set(_ID.findall(cited))
        and _numbers(said) <= _numbers(cited)
        and not _may_hold_a_secret(said)
    )


def _claims_too_much(said: str, config: SummaryConfig) -> bool:
    rest = said.lower()
    for truth in config.allowed:
        rest = truth.sub(" ", rest)
    return any(claim.search(rest) for claim in config.forbidden)


def _numbers(text: str) -> set[str]:
    return {group.joined for group in number_groups(text) if not group.ordinary_word}


def _may_hold_a_secret(text: str) -> bool:
    try:
        return screen_model_input(text) != text
    except SecretNotIsolated:
        return True
