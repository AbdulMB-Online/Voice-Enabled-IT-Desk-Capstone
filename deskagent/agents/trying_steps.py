"""Gives the caller one article step, and hears whether the problem is gone (VOI-23)."""

from deskagent.agents.asking import Asker, Stopped
from deskagent.agents.conversation import Conversation
from deskagent.agents.replies import guesses_in, interrupted, words_in
from deskagent.agents.wording import Wording
from deskagent.contracts import (
    Agent,
    ArticleStatus,
    AttemptResult,
    CallContext,
    CallFacts,
    GoalEnd,
    GoalResult,
    HeardReply,
    InstructTurn,
    ModelRole,
    RedactedText,
    Slot,
    TryStep,
)
from deskagent.contracts.turns import WORD_LIMIT
from deskagent.domain.conversation.config import ConversationSettings
from deskagent.domain.conversation.filling import cleared, revised
from deskagent.domain.conversation.numbers import pieces
from deskagent.domain.conversation.step_question import StepQuestion, StepReply, StepTold
from deskagent.domain.conversation.step_result import (
    StepAnswer,
    StepWent,
    against_a_fix,
    how_it_went,
    others_have_it,
)
from deskagent.domain.conversation.step_text import asks_for_a_secret
from deskagent.domain.triage.articles import steps_of
from deskagent.guardrails.injection import InjectionSigns, attempts_in
from deskagent.ports import AgentPorts, LLMPort, ModelRefused, ModelUnavailable, ReplyDidNotFit

STEP_PROMPT = "step_result"
_TRIES = 2  # an answer that settles nothing is asked about once more
# Any of these may mean that the article is the wrong one, so Triage decides again.
_MAY_CHANGE = (Slot.SCOPE, Slot.LOCATION, Slot.SERVICE)
_ATTEMPTS = {
    StepWent.FIXED: AttemptResult.FIXED,
    StepWent.STILL_FAILING: AttemptResult.STILL_FAILING,
    StepWent.REFUSED: AttemptResult.COULD_NOT_TRY,
}
_TOLD = {
    StepTold.FIXED: StepWent.FIXED,
    StepTold.STILL_FAILING: StepWent.STILL_FAILING,
    StepTold.COULD_NOT_TRY: StepWent.COULD_NOT,
    StepTold.UNCLEAR: StepWent.UNCLEAR,
}


class StepGiver:
    def __init__(
        self,
        ports: AgentPorts,
        reader: Conversation,
        wording: Wording,
        asker: Asker,
        llm: LLMPort,
        settings: ConversationSettings,
        injection: InjectionSigns,
    ) -> None:
        self._catalog = ports.catalog
        self._knowledge = ports.knowledge
        self._reader = reader
        self._wording = wording
        self._asker = asker
        self._llm = llm
        self._settings = settings
        self._injection = injection

    async def give(self, goal: TryStep, facts: CallFacts) -> GoalResult:
        context = CallContext(call_id=facts.call_id, client=Agent.CONVERSATION)
        article = await self._knowledge.article(context, goal.article_id)
        service = (await self._catalog.service(context, article.service_id)).name
        steps = steps_of(article.text) if article.status is ArticleStatus.CURRENT else ()
        if goal.step > len(steps) or not all(self._may_say(step, service) for step in steps):
            return GoalResult(end=GoalEnd.GAVE_UP, facts=facts)
        try:
            return await self._try(context, goal, facts, steps[goal.step - 1], service)
        except Stopped as stopped:
            return GoalResult(end=stopped.end, facts=stopped.kept_in(facts))

    def _may_say(self, step: str, service: str) -> bool:
        """Asked of every step before the first is given, so that no caller starts on an article
        that somebody may have tampered with."""
        fits = len(self._wording.step(step, service).split()) < WORD_LIMIT
        secret = asks_for_a_secret(step, self._settings.step_secrets, self._settings.step_harmless)
        return fits and not secret and not attempts_in(step, self._injection)

    async def _try(
        self, context: CallContext, goal: TryStep, facts: CallFacts, step: str, service: str
    ) -> GoalResult:
        def turn(say: str) -> InstructTurn:
            return InstructTurn(article_id=goal.article_id, step=goal.step, say=say)

        give, check = (
            turn(self._wording.step(step, service)),
            turn(self._wording.step_check(service)),
        )
        names = frozenset(pieces(service))
        asked, tries_left, may_wait = give, _TRIES, True

        async def tells(reply: HeardReply) -> bool:
            return self._tells_over_the_offer(reply, names)

        while tries_left > 0:
            reply = await self._asker.ask(asked, answers=tells)
            over_us = interrupted(reply)  # they had not heard it all, so it is no answer
            answer = how_it_went(guesses_in(reply), names)
            if answer.went is StepWent.UNCLEAR and not over_us:
                answer = await self._read_by_model(context, step, service, reply)
            if over_us or answer.more or others_have_it(guesses_in(reply)):
                changed = await self._changed(context, goal, facts, reply)
                if changed != facts:
                    return GoalResult(end=GoalEnd.CHANGED, facts=changed)
            attempt = None if over_us else _ATTEMPTS.get(answer.went)
            if attempt is not None:
                return GoalResult(end=GoalEnd.REACHED, facts=facts, attempt=attempt)
            asked = give if over_us or answer.went is StepWent.COULD_NOT else check
            if answer.went is StepWent.NOT_SAID and may_wait and not over_us:
                may_wait = False
                continue
            tries_left -= 1
        not_done = answer.went is StepWent.COULD_NOT and not over_us
        attempt = AttemptResult.COULD_NOT_TRY if not_done else AttemptResult.NO_ANSWER
        return GoalResult(end=GoalEnd.REACHED, facts=facts, attempt=attempt)

    def _tells_over_the_offer(self, reply: HeardReply, service: frozenset[str]) -> bool:
        """A failure still counts. "Yes" and "no" may be about the app, so they do not."""
        if words_in(reply) <= self._settings.app_reply_words:
            return False
        said = guesses_in(reply)
        went = how_it_went(said, service).went
        return others_have_it(said) or went in (
            StepWent.STILL_FAILING,
            StepWent.COULD_NOT,
            StepWent.REFUSED,
        )

    async def _read_by_model(
        self, context: CallContext, step: str, service: str, reply: HeardReply
    ) -> StepAnswer:
        """Only for words that no rule could read. It cannot overrule a denial or a doubt."""
        said = guesses_in(reply)
        guesses = tuple(guess for each in said for guess in each)
        question = StepQuestion(service=service, step=RedactedText(step), guesses=guesses)
        unclear = StepAnswer(StepWent.UNCLEAR, more=True)
        try:
            told = await self._llm.complete(
                context, ModelRole.CONVERSATION, STEP_PROMPT, question, StepReply
            )
        except (ModelUnavailable, ModelRefused, ReplyDidNotFit):
            return unclear
        went = _TOLD[told.answer]
        if went is StepWent.UNCLEAR or (went is StepWent.FIXED and against_a_fix(said)):
            return unclear
        # A new head count or place may be in the same words. It matters unless the problem is gone.
        return StepAnswer(went, more=went is not StepWent.FIXED)

    async def _changed(
        self, context: CallContext, goal: TryStep, facts: CallFacts, reply: HeardReply
    ) -> CallFacts:
        """What the caller said that may make this the wrong article. The symptom told again in
        other words is not that: Triage would choose the article anew in the middle of it."""
        number = goal.need_number
        after = await self._reader.correct(context, facts, _MAY_CHANGE, number, reply)
        before = next(need for need in facts.needs if need.number == number)
        same = {"symptom": before.symptom, "worked_before": before.worked_before}
        needs = tuple(
            need.model_copy(update=same) if need.number == number else need for need in after.needs
        )
        after = after.model_copy(update={"needs": needs})
        now = next(need for need in needs if need.number == number)
        if now.scope == before.scope and others_have_it(guesses_in(reply)):
            after = cleared(after, Slot.SCOPE, need_number=number)  # so Triage asks how many
        return revised(facts, after.model_copy(update={"revision": facts.revision}))
