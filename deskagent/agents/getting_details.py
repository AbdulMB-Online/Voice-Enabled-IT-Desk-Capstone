"""Gets one detail from the caller: asks, reads it back, and takes corrections (VOI-14)."""

from typing import Any

from deskagent.agents.asking import Asker, Stopped
from deskagent.agents.conversation import Answer, Conversation
from deskagent.agents.replies import (
    as_one_change,
    consent_in,
    digits_in,
    heard_it_all,
    interrupted,
)
from deskagent.agents.spoken_config import NOT_READ_BACK
from deskagent.agents.wording import Wording
from deskagent.contracts import (
    Agent,
    BlockReason,
    CallContext,
    CallFacts,
    Channel,
    Detail,
    GetDetail,
    GoalEnd,
    GoalResult,
    HeardReply,
    RedactedText,
    Slot,
    Unresolved,
)
from deskagent.contracts.turns import KEYPAD_SLOTS
from deskagent.domain.conversation.consent import About, Consent
from deskagent.domain.conversation.filling import cleared, confirmed, detail_of
from deskagent.domain.conversation.reply_question import ReplyMeaning
from deskagent.ports import AgentPorts, Blocked

# Said only when the guard allows it.
_NUMBERS = frozenset({Slot.EMPLOYEE_ID, Slot.TICKET_REF, Slot.SCOPE, Slot.DEADLINE, Slot.PRINCIPAL})


class DetailGetter:
    def __init__(
        self, ports: AgentPorts, reader: Conversation, wording: Wording, asker: Asker
    ) -> None:
        self._ports = ports
        self._asker = asker
        self._reader = reader
        self._wording = wording

    async def get(self, goal: GetDetail, facts: CallFacts) -> GoalResult:
        attempt = _Attempt(self._ports, self._reader, self._wording, self._asker, goal, facts)
        return await attempt.run()


class _Attempt:
    """One goal under way. Each value turned down and each unusable answer costs a try."""

    def __init__(
        self,
        ports: AgentPorts,
        reader: Conversation,
        wording: Wording,
        asker: Asker,
        goal: GetDetail,
        facts: CallFacts,
    ) -> None:
        self._asker = asker
        self._lookup = ports.lookup
        self._reader = reader
        self._wording = wording
        self._slot, self._need = goal.slot, goal.need_number
        self._before = self._facts = facts
        self._context = CallContext(call_id=facts.call_id, client=Agent.CONVERSATION)
        self._tries_left = goal.tries
        self._asked = False
        self._keypad = goal.slot in KEYPAD_SLOTS  # until the caller speaks instead
        self._refused: list[object] = []  # every value that did not get a yes
        self._unresolved: Unresolved | None = None
        self._second: object = None  # the closest other match, once offered
        self._unclear: object = None  # the value whose read-back got no clear answer
        self._not_said: set[object] = set()  # tickets the guard would not let us read back

    async def run(self) -> GoalResult:
        try:
            end = await self._pursue()
        except Stopped as stopped:
            end = stopped.end
            self._facts = stopped.kept_in(self._facts)
        facts = as_one_change(self._before, self._facts)
        return GoalResult(end=end, facts=facts, unresolved=self._unresolved)

    async def _pursue(self) -> GoalEnd:
        while self._tries_left > 0:
            heard = detail_of(self._facts, self._slot, need_number=self._need)
            fixed = self._slot is Slot.EMPLOYEE_ID and heard is not None and heard.confirmed
            if fixed or (heard is not None and self._slot in NOT_READ_BACK):
                return GoalEnd.REACHED
            ended = await (self._ask() if heard is None else self._read_back(heard))
            if ended is not None:
                return ended
        return GoalEnd.GAVE_UP

    async def _ask(self) -> GoalEnd | None:
        by_keypad = self._asked and self._keypad
        turn = (
            self._wording.keypad(self._slot)
            if by_keypad
            else self._wording.ask(self._slot, again=self._asked)
        )
        reply = await self._asker.ask(turn, answers=self._names_it)
        self._asked = True
        digits = digits_in(reply, self._slot)
        if digits is not None:
            return await self._key_in(digits, reply.turn)
        before = self._facts
        understood = await self._reader.hear(
            self._context, self._facts, self._slot, self._need, reply
        )
        self._facts = understood.facts
        if understood.answer is Answer.NOTHING_TO_RECORD:
            return self._there_is_none()
        if understood.answer is Answer.UNRESOLVED and understood.said is not None:
            self._unresolved = Unresolved(slot=self._slot, said=understood.said)
            return GoalEnd.UNRESOLVED
        if by_keypad:  # they spoke instead
            self._keypad = False
        if understood.answer is Answer.RECORDED:
            return None
        if self._facts != before:
            return GoalEnd.CHANGED
        if not by_keypad:
            self._tries_left -= 1
        return None

    async def _names_it(self, reply: HeardReply) -> bool:
        """Only what is read back next, in case it was about something else."""
        return self._slot not in NOT_READ_BACK and await self._reader.names_a_value(
            self._context, self._facts, self._slot, reply
        )

    async def _read_back(self, heard: Detail[Any]) -> GoalEnd | None:
        if self._slot in _NUMBERS:
            may_say = await self._may_say(heard.value)
            if not may_say:
                return self._cannot_say(heard, verified=may_say is not None)
        said = await self._wording.said(self._context, self._slot, heard.value)
        if heard.value == self._second:
            turn = self._wording.did_you_mean(self._slot, said)
        else:
            again = heard.value == self._unclear
            on_the_phone = self._facts.channel is Channel.PHONE
            push = self._slot is Slot.EMPLOYEE_ID and on_the_phone
            turn = self._wording.read_back(self._slot, said, again=again, push=push)
        reply = await self._asker.ask(turn, answers=self._names_it, yes_or_no=About.DETAIL)
        digits = digits_in(reply, self._slot)
        if digits is not None:
            return await self._key_in(digits, reply.turn)
        answer = consent_in(reply, About.DETAIL, turn.say)
        if answer is Consent.YES:
            self._facts = confirmed(self._facts, self._slot, need_number=self._need)
            return GoalEnd.REACHED
        self._tries_left -= 1
        self._refused.append(heard.value)
        if answer is Consent.NO:
            self._turned_down(reply.turn)
            return None
        asked_before = heard.value == self._unclear  # so this time we asked for a yes or a no
        self._unclear = heard.value
        before = self._facts
        understood = await self._reader.hear(
            self._context, self._facts, self._slot, self._need, reply
        )
        self._facts = understood.facts
        if understood.answer is Answer.NOTHING_TO_RECORD:
            return self._there_is_none()
        now = detail_of(self._facts, self._slot, need_number=self._need)
        if now != heard:
            return None
        if self._facts != before:
            return GoalEnd.CHANGED
        said_again = understood.answer is Answer.RECORDED  # so any number in it is this one
        if said_again and consent_in(reply, About.DETAIL, turn.say, numbers=True) is Consent.YES:
            self._facts = confirmed(self._facts, self._slot, need_number=self._need)
            return GoalEnd.REACHED
        if answer is not Consent.UNCLEAR:
            self._turned_down(reply.turn)
            return None
        # One remark that no rule can read may be anything, so it only counts the second time.
        if (
            asked_before
            and not interrupted(reply)
            and await self._reader.could_be_a_yes(self._context, reply)
        ):
            self._facts = confirmed(self._facts, self._slot, need_number=self._need)
            return GoalEnd.REACHED
        return await self._ask_a_model(turn.say, reply) if asked_before else None

    async def _ask_a_model(self, question: str, reply: HeardReply) -> GoalEnd | None:
        """For a reply that no rule could read, the second time round (VOI-34)."""
        meaning = await self._reader.meaning_of(self._context, question, reply)
        if meaning is ReplyMeaning.REFUSES:
            self._turned_down(reply.turn)
        if (
            meaning is ReplyMeaning.AGREES
            and self._slot is not Slot.EMPLOYEE_ID  # a push cannot be taken back
            and heard_it_all(reply)
            and await self._reader.may_be_taken_as_a_yes(self._context, reply)
        ):
            self._facts = confirmed(self._facts, self._slot, need_number=self._need)
            return GoalEnd.REACHED
        return None

    def _there_is_none(self) -> GoalEnd:
        """No deadline is an answer. Without a ticket number, a person has to take over."""
        return GoalEnd.GAVE_UP if self._slot is Slot.TICKET_REF else GoalEnd.REACHED

    def _turned_down(self, turn: int) -> None:
        self._asked = True
        self._facts = cleared(self._facts, self._slot, need_number=self._need)
        self._offer_another(turn)

    def _cannot_say(self, heard: Detail[Any], *, verified: bool) -> GoalEnd | None:
        """Asked again in the same words whatever the reason. A ticket number that a verified
        caller gives in two replies was not misheard, so Triage applies the policy to it."""
        if verified and self._slot is Slot.TICKET_REF:
            if heard.value in self._not_said:
                said = RedactedText(str(heard.value))
                self._unresolved = Unresolved(slot=self._slot, said=said)
                return GoalEnd.UNRESOLVED
            self._not_said.add(heard.value)
        self._tries_left -= 1
        self._asked = True
        self._facts = cleared(self._facts, self._slot, need_number=self._need)
        return None

    async def _may_say(self, value: object) -> bool | None:
        """None before anyone is verified, which says nothing about the ticket."""
        try:
            return await self._lookup.may_read_back(self._slot, str(value))
        except Blocked as blocked:
            if blocked.reason is not BlockReason.NOT_VERIFIED:
                raise
            return None

    async def _key_in(self, digits: RedactedText, turn: int) -> GoalEnd | None:
        keyed = await self._reader.key_in(
            self._context, self._facts, self._slot, self._need, digits, turn
        )
        if keyed is None:
            self._tries_left -= 1
            return None
        self._facts = keyed
        return GoalEnd.REACHED

    def _offer_another(self, turn: int) -> None:
        if self._second is not None:
            return
        self._facts = self._reader.second_choice(
            self._facts, self._slot, self._need, turn, self._refused
        )
        other = detail_of(self._facts, self._slot, need_number=self._need)
        self._second = other.value if other is not None else None
