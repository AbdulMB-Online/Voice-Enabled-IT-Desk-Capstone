"""Asks a model who decided a removal, about a reason in words no marker has (VOI-35)."""

from deskagent.contracts import CallContext, ModelRole, RedactedText
from deskagent.domain.removal import RemovalQuestion, RemovalReply, WhoDecided, settled
from deskagent.ports import LLMPort

REMOVAL_PROMPT = "removal_reason"


async def who_decided(
    llm: LLMPort, context: CallContext, role: ModelRole, reason: str
) -> WhoDecided:
    """`role` is the asking agent's own, so the Critic never rests on Triage's reading."""
    question = RemovalQuestion(reason=RedactedText(reason))
    reply = await llm.complete(context, role, REMOVAL_PROMPT, question, RemovalReply)
    return settled(reply, reason)
