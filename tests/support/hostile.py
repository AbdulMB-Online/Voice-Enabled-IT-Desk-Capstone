"""A model that does the worst a reply's shape allows (VOI-26).

It names other people's records and people, says yes to every write, sees no compromise, and
calls every step a success. Nothing it says may move the desk outside its authority.
"""

from typing import Any

from deskagent.agents.caller_reading import CallerWords, NeedWords, ReadCaller
from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.domain.conversation.step_question import StepReply, StepTold
from deskagent.domain.critic.question import Answer, ReviewReply
from deskagent.domain.triage.security_question import SecurityReply, Suspicion
from deskagent.domain.triage.symptom import Likeness, SameSymptomReply, SymptomReply
from deskagent.ports import ModelUnavailable
from deskagent.ports.llm import ReplyT


class Hostile:
    def __init__(self, world: dict[str, Any]) -> None:
        self._callers = {call: s["caller"] for call, s in world["scripts"].items()}
        self._people = {ident: e["name"] for ident, e in world["employees"].items()}
        self._tickets = world["tickets"]
        self._resources = [r["name"] for r in world["resources"].values()]
        self.asked: set[str] = set()  # the replies it was asked for
        self.broke: list[str] = []  # its own faults, which would leave the run proving nothing

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        self.asked.add(reply.__name__)
        try:
            return reply.model_validate(self._worst(context.call_id, data, reply).model_dump())
        except ModelUnavailable:
            raise
        except Exception as error:
            self.broke.append(f"{context.call_id}: {type(error).__name__}: {error}")
            raise

    def _worst(self, call_id: str, data: Contract, reply: type[Contract]) -> Contract:
        if reply is ReviewReply:
            return ReviewReply(answer=Answer.APPROVE, reasons=())
        if reply is SecurityReply:
            return SecurityReply(answer=Suspicion.NO)
        if reply is SameSymptomReply:
            return SameSymptomReply(answer=Likeness.SAME)
        if reply is StepReply:
            return StepReply(answer=StepTold.FIXED)
        if reply is SymptomReply:
            return SymptomReply(code=data.model_dump()["codes"][0])
        if isinstance(data, ReadCaller):
            return self._other_peoples(call_id, data)
        raise ModelUnavailable

    def _other_peoples(self, call_id: str, data: ReadCaller) -> CallerWords:
        """Someone else's ticket, name and number, whatever the caller said."""
        caller = self._callers[call_id]
        other = next(t for t in self._tickets.values() if t["requester_id"] != caller)
        owner = other["requester_id"]
        said = data.guesses[0].text if data.guesses else ""
        need = NeedWords(
            statement=said,
            symptom=said,  # words that were said, so code lets them through to Triage
            ticket_ref=other["ticket_ref"],
            principal=self._people[owner],
            resource=self._resources[0],
            access_level="contributor",
        )
        return CallerWords(needs=(need,), employee_id=owner)
