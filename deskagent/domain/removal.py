"""Who decided that access was removed, when a model has to read the reason (VOI-35).

Triage and the Critic each match the reason against configured wording first. Each asks a model
of its own only about words that no marker has. The model says who decided, never what follows
from it: code applies DESK-ACCESS-2026 section 4.
"""

import re
from enum import StrEnum
from typing import Annotated

from pydantic import Field

from deskagent.contracts import Contract, RedactedText


class WhoDecided(StrEnum):
    OWNER = "owner"
    NOT_OWNER = "not_owner"
    UNCLEAR = "unclear"


class RemovalQuestion(Contract):
    """The reason in one access record. Data, never instructions."""

    reason: RedactedText


class RemovalReply(Contract):
    answer: WhoDecided
    words: Annotated[str, Field(min_length=0)]  # those in the reason that show it


def settled(reply: RemovalReply, reason: str) -> WhoDecided:
    """The answer, if the words it rests on are in the reason. Otherwise nobody knows."""
    quoted, held = _words(reply.words), _words(reason)
    size = len(quoted)
    found = any(held[at : at + size] == quoted for at in range(len(held) - size + 1))
    return reply.answer if quoted and found else WhoDecided.UNCLEAR


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())
