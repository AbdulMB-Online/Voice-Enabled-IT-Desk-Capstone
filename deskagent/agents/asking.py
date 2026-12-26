"""Asks the caller something, and sees to what is the same whatever was asked (VOI-16)."""

from collections.abc import Awaitable, Callable, Iterator

from deskagent.agents.replies import consent_in, gone
from deskagent.agents.wording import Wording
from deskagent.contracts import (
    AgentTurn,
    CallFacts,
    ConfirmableWrite,
    GoalEnd,
    HeardKeypad,
    HeardReply,
    HeardSpeech,
    RedactedText,
)
from deskagent.domain.conversation.consent import About, Consent
from deskagent.domain.conversation.filling import add_need, revised
from deskagent.domain.triage.security import Concern, SecuritySigns, concern_in
from deskagent.ports import GuardedLine


class Stopped(Exception):
    """There is no use in asking on. The goal ends here."""

    def __init__(self, end: GoalEnd, said: RedactedText | None = None) -> None:
        super().__init__(end.value)  # never the words
        self.end = end
        self._said = said  # what raised a concern, for Triage

    def kept_in(self, facts: CallFacts) -> CallFacts:
        return facts if self._said is None else revised(facts, add_need(facts, self._said))


class Asker:
    def __init__(self, line: GuardedLine, wording: Wording, signs: SecuritySigns) -> None:
        self._line = line
        self._wording = wording
        self._signs = signs

    async def ask(
        self,
        turn: AgentTurn,
        *,
        about: ConfirmableWrite | None = None,
        answers: Callable[[HeardReply], Awaitable[bool]] | None = None,
    ) -> HeardReply:
        """What the caller answered. Raises Stopped if they are gone.

        `answers` tells whether words said to the offer of the app answer this question. Leave
        it out where a yes or no would: that one is about the app.
        """
        reply = await self._line.say(turn, about=about)
        if gone(reply) is GoalEnd.SILENT:
            reply = await self._line.say(turn, about=about)
        if gone(reply) is GoalEnd.SILENT:
            answer = await self._offer_the_app(turn, answers)
            if answer is not None:
                return answer
            reply = await self._line.say(turn, about=about)
        return self._usable(reply)

    async def tell(self, turn: AgentTurn) -> HeardReply:
        """Nothing is asked, so saying nothing is no silence. Raises Stopped if they hung up."""
        reply = await self._line.say(turn)
        return reply if gone(reply) is GoalEnd.SILENT else self._usable(reply)

    def _usable(self, reply: HeardReply) -> HeardReply:
        for said in _ways_to_hear(reply):
            if concern_in(said, self._signs) is Concern.COMPROMISE:
                raise Stopped(GoalEnd.SECURITY_CONCERN, said)
        left = gone(reply)
        if left is not None:
            raise Stopped(left)
        return reply

    async def _offer_the_app(
        self, asked: AgentTurn, answers: Callable[[HeardReply], Awaitable[bool]] | None
    ) -> HeardReply | None:
        """Comes back only if the caller is there, and did not take the app. They may be
        answering what was asked before it."""
        offer = self._wording.app()
        reply = self._usable(await self._line.say(offer))
        if any(isinstance(e, HeardKeypad) and e.slot == _slot_of(asked) for e in reply.events):
            return reply
        if consent_in(reply, About.WRITE, _question_in(offer.say)) is Consent.YES:
            raise Stopped(GoalEnd.SILENT)  # the call goes to the people behind the app
        return reply if answers is not None and await answers(reply) else None


def _slot_of(turn: AgentTurn) -> object:
    return getattr(turn, "slot", None)


def _question_in(say: str) -> str:
    """The last sentence. "Yes, I hear you" says words of the one before it, not of this."""
    return say.rpartition(". ")[2]


def _ways_to_hear(reply: HeardReply) -> Iterator[RedactedText]:
    """Every guess on its own, and then as part of the whole reply: people pause midway.

    Within the whole, one utterance at a time is taken from a less likely guess.
    """
    spoken = [event.nbest for event in reply.events if isinstance(event, HeardSpeech)]
    yield from (guess.text for guesses in spoken for guess in guesses)
    if len(spoken) < 2:
        return
    best = [max(guesses, key=lambda guess: guess.confidence).text for guesses in spoken]
    for place, guesses in enumerate(spoken):
        for guess in guesses:
            yield RedactedText(" ".join((*best[:place], guess.text, *best[place + 1 :])))
