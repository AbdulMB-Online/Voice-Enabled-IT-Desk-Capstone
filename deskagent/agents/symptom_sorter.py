"""Sorts a symptom for comparison across calls, after its call is over (VOI-25).

It asks Triage's own question. Nothing it answers can reach a decision.
"""

from dataclasses import dataclass

from deskagent.contracts import Agent, CallContext, CallId, ModelRole, RedactedText
from deskagent.domain.triage.config import TriageConfig
from deskagent.domain.triage.incident_match import OTHER, normalise
from deskagent.domain.triage.symptom import SymptomQuestion, SymptomReply
from deskagent.ports import LLMPort, PortError

_PROMPT = "symptom"
_NOT_COMPARED = frozenset({OTHER, "access_missing"})  # lost access is not a shared fault


@dataclass
class SymptomSorter:
    llm: LLMPort
    config: TriageConfig

    async def code(self, call_id: CallId, symptom: RedactedText) -> str | None:
        """None when the symptom cannot be compared with another."""
        codes = tuple(sorted(self.config.symptom_codes))
        context = CallContext(call_id=call_id, client=Agent.TRIAGE)
        try:
            reply = await self.llm.complete(
                context,
                ModelRole.TRIAGE,
                _PROMPT,
                SymptomQuestion(text=symptom, codes=codes),
                SymptomReply,
            )
        except PortError:
            return None
        code = normalise(reply.code, codes)
        return None if code in _NOT_COMPARED else code
