"""Asks the caller for a clear yes or no to one exact write (VOI-14)."""

from deskagent.agents.conversation import Conversation
from deskagent.agents.replies import consent_in, digits_in, gone, interrupted
from deskagent.agents.wording import Wording
from deskagent.contracts import (
    Agent,
    AgreeToWrite,
    CallContext,
    CallFacts,
    ConfirmableWrite,
    Confirmation,
    GoalEnd,
    GoalResult,
    HeardReply,
    NoteAction,
    Slot,
    TicketAction,
)
from deskagent.domain.conversation.consent import About, Consent
from deskagent.domain.conversation.filling import cleared, detail_of
from deskagent.ports import AgentPorts


class WriteAsker:
    def __init__(self, ports: AgentPorts, reader: Conversation, wording: Wording) -> None:
        self._line = ports.line
        self._reader = reader
        self._wording = wording

    async def agree(self, goal: AgreeToWrite, facts: CallFacts) -> GoalResult:
        context = CallContext(call_id=facts.call_id, client=Agent.CONVERSATION)
        need = next(need for need in facts.needs if need.number == goal.need_number)
        if goal.ticket_status is not None:
            told = await self._line.say(
                await self._wording.ticket_status(context, goal.ticket_status)
            )
            if gone(told) is GoalEnd.HUNG_UP:
                return GoalResult(end=GoalEnd.HUNG_UP, facts=facts)
            changed = await self._changed(context, goal, facts, told)
            if changed != facts:
                return GoalResult(end=GoalEnd.CHANGED, facts=changed)
            if interrupted(told) and consent_in(told, About.WRITE, "") is Consent.NO:
                return _answered(goal, facts, agreed=False, turn=told.turn)
        for again in (False, True):
            turn = await self._wording.write(context, goal.action, need, again=again)
            reply = await self._line.say(turn, about=goal.action)
            left = gone(reply)
            if left is not None:
                return GoalResult(end=left, facts=facts)
            said = consent_in(reply, About.WRITE, turn.say)
            if said in (Consent.YES, Consent.NO):
                return _answered(goal, facts, agreed=said is Consent.YES, turn=reply.turn)
            changed = await self._changed(context, goal, facts, reply)
            if changed != facts:
                return GoalResult(end=GoalEnd.CHANGED, facts=changed)
            if said is Consent.ANOTHER:
                return await self._which(context, goal, facts, reply.turn)
            if said is Consent.NO_AND_MORE:
                return _answered(goal, facts, agreed=False, turn=reply.turn)
        return GoalResult(end=GoalEnd.GAVE_UP, facts=facts)

    async def _changed(
        self, context: CallContext, goal: AgreeToWrite, facts: CallFacts, reply: HeardReply
    ) -> CallFacts:
        number = goal.need_number
        slots = _in_the_record(goal.action)
        after = await self._reader.correct(context, facts, slots, number, reply)
        if not isinstance(goal.action, NoteAction):
            return after
        # The ticket belongs to the workspace, unless the caller named another ticket too.
        workspace, ticket = (
            detail_of(facts, slot, need_number=number) == detail_of(after, slot, need_number=number)
            for slot in (Slot.RESOURCE, Slot.TICKET_REF)
        )
        moved = not workspace and ticket
        return cleared(after, Slot.TICKET_REF, need_number=number) if moved else after

    async def _which(
        self, context: CallContext, goal: AgreeToWrite, facts: CallFacts, asked: int
    ) -> GoalResult:
        """Nothing is written for the wrong target. If they name no other, it was a no."""
        slot = _in_the_record(goal.action)[0]
        if isinstance(goal.action, NoteAction) and (
            detail_of(facts, slot, need_number=goal.need_number) is None
        ):
            slot = Slot.RESOURCE  # that is how the ticket was found
        reply = await self._line.say(self._wording.ask(slot))
        left = gone(reply)
        if left is not None:
            return GoalResult(end=left, facts=facts)
        named: CallFacts | None
        digits = digits_in(reply, slot)
        if digits is None:
            named = await self._reader.correct(context, facts, (slot,), goal.need_number, reply)
        else:
            named = await self._reader.key_in(
                context, facts, slot, goal.need_number, digits, reply.turn
            )
        if named is None or named == facts:
            return _answered(goal, facts, agreed=False, turn=asked)
        return GoalResult(end=GoalEnd.CHANGED, facts=named)


def _in_the_record(action: ConfirmableWrite) -> tuple[Slot, ...]:
    """The details a caller may change in answer to the question, the target first."""
    if isinstance(action, NoteAction):
        return (Slot.TICKET_REF, Slot.RESOURCE, Slot.DEADLINE)
    if isinstance(action, TicketAction):
        if action.access_level is not None:
            return (Slot.RESOURCE, Slot.ACCESS_LEVEL, Slot.DEADLINE)
        return (Slot.SERVICE, Slot.DEADLINE)
    return (Slot.SERVICE, Slot.LOCATION, Slot.SCOPE)


def _answered(goal: AgreeToWrite, facts: CallFacts, *, agreed: bool, turn: int) -> GoalResult:
    return GoalResult(
        end=GoalEnd.REACHED if agreed else GoalEnd.DECLINED,
        facts=facts,
        confirmation=Confirmation(
            action_fingerprint=goal.action.fingerprint,
            facts_revision=facts.revision,
            agreed=agreed,
            turn=turn,
        ),
    )
