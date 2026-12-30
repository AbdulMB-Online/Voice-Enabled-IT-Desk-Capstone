"""Asks the caller for a clear yes or no to one exact write (VOI-14)."""

from deskagent.agents.asking import Asker, Stopped
from deskagent.agents.conversation import Conversation
from deskagent.agents.replies import consent_in, digits_in, guesses_in, interrupted
from deskagent.agents.wording import Wording
from deskagent.contracts import (
    Agent,
    AgreeToWrite,
    AttemptResult,
    CallContext,
    CallFacts,
    ConfirmableWrite,
    Confirmation,
    GoalEnd,
    GoalResult,
    HeardReply,
    NoteAction,
    ReportAction,
    Slot,
    TicketAction,
    TicketState,
)
from deskagent.domain.conversation.consent import About, Consent
from deskagent.domain.conversation.filling import cleared, detail_of
from deskagent.domain.conversation.reply_question import ReplyMeaning
from deskagent.domain.conversation.step_result import says_it_fails


class WriteAsker:
    def __init__(self, reader: Conversation, wording: Wording, asker: Asker) -> None:
        self._asker = asker
        self._reader = reader
        self._wording = wording

    async def agree(self, goal: AgreeToWrite, facts: CallFacts) -> GoalResult:
        try:
            return await self._agree(goal, facts)
        except Stopped as stopped:
            return GoalResult(end=stopped.end, facts=stopped.kept_in(facts))

    async def _agree(self, goal: AgreeToWrite, facts: CallFacts) -> GoalResult:
        context = CallContext(call_id=facts.call_id, client=Agent.CONVERSATION)
        need = next(need for need in facts.needs if need.number == goal.need_number)
        if goal.ticket_status is not None:
            told = await self._asker.tell(
                await self._wording.ticket_status(context, goal.ticket_status)
            )
            changed = await self._changed(context, goal, facts, told)
            if changed != facts:
                return GoalResult(end=GoalEnd.CHANGED, facts=changed)
            if interrupted(told) and consent_in(told, About.WRITE, "") is Consent.NO:
                return _answered(goal, facts, agreed=False, turn=told.turn)

        async def names_a_change(said: HeardReply) -> bool:
            if _came_back(goal, said):
                return True
            slots = _in_the_record(goal.action)
            return any([await self._reader.names_a_value(context, facts, s, said) for s in slots])

        for again in (False, True):
            turn = await self._wording.write(context, goal.action, need, again=again)
            reply = await self._asker.ask(
                turn, about=goal.action, answers=names_a_change, yes_or_no=About.WRITE
            )
            if _came_back(goal, reply):
                changed = await self._changed(context, goal, facts, reply)
                if changed != facts:
                    return GoalResult(end=GoalEnd.CHANGED, facts=changed)
                failing = {"attempt": AttemptResult.STILL_FAILING}
                no = _answered(goal, facts, agreed=False, turn=reply.turn)
                return no.model_copy(update=failing)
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
            # A model may find a no in other words. It is never asked for a yes (VOI-34).
            if again:
                meaning = await self._reader.meaning_of(context, turn.say, reply)
                if meaning is ReplyMeaning.REFUSES:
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

        async def names_it(said: HeardReply) -> bool:
            return await self._reader.names_a_value(context, facts, slot, said)

        reply = await self._asker.ask(
            self._wording.ask(slot), answers=names_it, yes_or_no=About.WRITE
        )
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
    if isinstance(action, ReportAction):
        return (Slot.SERVICE, Slot.LOCATION, Slot.SCOPE, Slot.DEADLINE)
    return (Slot.SERVICE, Slot.LOCATION, Slot.SCOPE)


def _came_back(goal: AgreeToWrite, reply: HeardReply) -> bool:
    """Whether "I can record that the problem is solved" was told that it is not."""
    action = goal.action
    solved = isinstance(action, TicketAction) and (
        action.state is TicketState.RESOLVED_FIRST_CONTACT
    )
    return solved and says_it_fails(guesses_in(reply))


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
