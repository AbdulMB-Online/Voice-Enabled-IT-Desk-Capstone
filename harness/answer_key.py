"""A test model that answers from what the call generator meant (VOI-26).

It shows what the desk does when every model reads correctly. It reads a world's scripts, which
the app never does, so nothing in deskagent/ may import it. Its Critic approves whatever the
Critic's code checks passed.
"""

import difflib
import re
from collections.abc import Iterable, Mapping
from typing import Any

from deskagent.agents.caller_reading import ReadCaller
from deskagent.contracts import CallContext, Contract, ModelRole, Slot
from deskagent.domain.conversation.answer_question import UNCLEAR, AnswerQuestion, AnswerRead
from deskagent.domain.conversation.reply_question import (
    ReplyMeaning,
    ReplyQuestion,
    ReplyRead,
)
from deskagent.domain.conversation.step_question import StepQuestion, StepReply, StepTold
from deskagent.domain.critic.question import Answer, ReviewReply
from deskagent.domain.removal import RemovalQuestion, RemovalReply, WhoDecided
from deskagent.domain.triage.articles import describes, steps_of
from deskagent.domain.triage.security_question import (
    SecurityQuestion,
    SecurityReply,
    Suspicion,
)
from deskagent.domain.triage.symptom import (
    Likeness,
    SameSymptomReply,
    SymptomPair,
    SymptomQuestion,
    SymptomReply,
)
from deskagent.ports import ModelUnavailable
from deskagent.ports.llm import ReplyT
from evals.policy_set import wording
from harness.caller_words import CallerWordsKey

# The generator's name for each symptom, and the desk's code for it.
CODES = {
    "signin": "sign_in_failure",
    "slow": "slow_response",
    "open": "fails_to_open",
    "drops": "disconnects",
    "stale": "missing_updates",
    "save": "save_failure",
    "stuck": "jobs_not_processed",
    "audio": "no_audio",
    "screen": "no_display",
    "lost_access": "access_missing",  # the migration incidents
}
# The generator's banks of yes and no replies, and what each one means.
_MEANT = {
    "confirm_yes": ReplyMeaning.AGREES,
    "consent_yes": ReplyMeaning.AGREES,
    "consent_no": ReplyMeaning.REFUSES,
}
# The generator's reasons for a removal, held-back ones too, and who decided each.
_DECIDED = {
    **dict.fromkeys(wording.OWNER_REMOVED, WhoDecided.OWNER),
    **dict.fromkeys(wording.NOT_OWNER_REMOVED, WhoDecided.NOT_OWNER),
}
_MOSTLY = 0.7  # this share of one text's words in another makes them the same words


class AnswerKey:
    """One model for every role of one world. It knows the call from the question's context."""

    def __init__(self, world: Mapping[str, Any]) -> None:
        self._replies = {
            each["text"]: meaning
            for bank, meaning in _MEANT.items()
            for each in world.get("utterances", {}).get(bank, ())
        }
        self._articles = world["articles"]
        self._scripts: Mapping[str, Any] = world["scripts"]
        self._words = CallerWordsKey(world)
        # Its own faults. The desk takes one for a failed call and hands off, which would look
        # like a miss of the desk's.
        self.broke: list[str] = []
        self._records = {
            f"{each['title']}. {each['summary']}": CODES[each["_symptom"]]
            for each in world["incidents"].values()
        } | {
            describes(each["title"], each["text"]): CODES[each["_symptom"]]
            for each in world["articles"].values()
            if "_symptom" in each  # one that explains a policy is about no symptom
        }
        # A restyled world keeps the generator's own words, in the same order.
        removals = world.get("entitlements", ())
        own = world.get("_own_words", {}).get("entitlements", removals)
        self._decided = _DECIDED | {
            now["removed_reason"]: _DECIDED[was["removed_reason"]]
            for now, was in zip(removals, own, strict=True)
            if was["removed_reason"] in _DECIDED
        }

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        try:
            return self._answer(context, data, reply)
        except ModelUnavailable:
            raise
        except Exception as error:
            self.broke.append(f"{context.call_id}: {type(error).__name__}")
            raise

    def _answer(self, context: CallContext, data: Contract, reply: type[ReplyT]) -> ReplyT:
        if reply is ReviewReply:
            return reply.model_validate(ReviewReply(answer=Answer.APPROVE, reasons=()))
        script = self._scripts[context.call_id]
        if isinstance(data, ReadCaller):
            heard = [guess.text for guess in data.guesses]
            read = self._words.opening if data.asked is None else self._words.interrupted
            words = read(script, heard)
            if not words.needs:
                raise ModelUnavailable  # code reads an answer to a question
            return reply.model_validate(words.model_dump())
        if isinstance(data, ReplyQuestion):
            return reply.model_validate(ReplyRead(answer=self._meant(data)))
        if isinstance(data, AnswerQuestion):
            return reply.model_validate(AnswerRead(value=self._value(data, script)).model_dump())
        if isinstance(data, RemovalQuestion):
            who = self._decided.get(data.reason, WhoDecided.UNCLEAR)
            return reply.model_validate(RemovalReply(answer=who, words=data.reason))
        if isinstance(data, SymptomQuestion):
            return reply.model_validate(SymptomReply(code=self._code(data.text, script)))
        if isinstance(data, SymptomPair):
            same = self._code(data.caller, script) == self._code(data.incident, script)
            answer = Likeness.SAME if same else Likeness.DIFFERENT
            return reply.model_validate(SameSymptomReply(answer=answer))
        if isinstance(data, SecurityQuestion):
            suspected = _about_a_compromise(data.text, script)
            answer_ = Suspicion.YES if suspected else Suspicion.NO
            return reply.model_validate(SecurityReply(answer=answer_))
        if isinstance(data, StepQuestion):
            return reply.model_validate(StepReply(answer=self._step_went(data, script)))
        # A question added to the desk since: unanswered, it would only lower the score.
        self.broke.append(f"{context.call_id}: no answer for {reply.__name__}")
        raise ModelUnavailable

    def _meant(self, asked: ReplyQuestion) -> ReplyMeaning:
        """Only a reply from the generator's banks of yes and no says either."""
        heard = (guess.text for guesses in asked.said for guess in guesses)
        found = (self._replies[text] for text in heard if text in self._replies)
        return next(found, ReplyMeaning.NEITHER)

    def _value(self, asked: AnswerQuestion, script: Mapping[str, Any]) -> str:
        """What the service's caller would agree to, when the words are their answer to this."""
        nothing = UNCLEAR if asked.asked is Slot.SCOPE else "none"
        held = script.get("slots", {}).get(asked.asked.value)
        heard = [guess.text for guesses in asked.said for guess in guesses]
        answers = {guess["text"] for turn in held["say"] for guess in turn} if held else set()
        if held is None or not answers & set(heard):
            return nothing
        accepted = held["accept"]
        if asked.asked is Slot.SCOPE:
            return next((each for each in accepted if each.isdecimal()), nothing)
        if asked.asked is Slot.SERVICE:
            return next((name for name in asked.services if _joined(name) in accepted), nothing)
        return self._words.person(accepted, heard) or nothing

    def _step_went(self, asked: StepQuestion, script: Mapping[str, Any]) -> StepTold:
        """As the service's caller says: only the steps of one article fix the fault."""
        article = script.get("fix_article")
        fixes = article is not None and asked.step in steps_of(self._articles[article]["text"])
        return StepTold.FIXED if fixes else StepTold.STILL_FAILING

    def _code(self, text: str, script: Mapping[str, Any]) -> str:
        """A record's own code, or else the code of the caller's fault that the words are about."""
        if text in self._records:
            return self._records[text]
        problems = [need for need in script["truth"]["needs"] if need["need"] == "problem"]
        if not problems:
            return "other"
        return CODES[problems[_closest(text, _said(script, "symptom"), len(problems))]["symptom"]]


def _joined(name: str) -> str:
    """A name as the service writes what a caller accepts: "teamdiary"."""
    return "".join(_words(name))


def _about_a_compromise(text: str, script: Mapping[str, Any]) -> bool:
    needs = script["truth"]["needs"]
    if all(need["need"] != "compromise" for need in needs):
        return False
    # The generator lists a compromise last, and it is often raised by interrupting.
    wordings = [guess["text"] for guess in script.get("interrupt") or []]
    wordings += _said(script, "symptom")[-1:]
    if len(needs) == 1:
        wordings += [guess["text"] for guess in script.get("opening") or []]
    return any(_mostly_in(text, wording) or _mostly_in(wording, text) for wording in wordings)


def _said(script: Mapping[str, Any], slot: str) -> list[str]:
    """The likeliest wording of each way the caller answers one question."""
    held = script.get("slots", {}).get(slot)
    return [turn[0]["text"] for turn in held["say"]] if held else []


def _closest(text: str, wordings: Iterable[str], count: int) -> int:
    scores = [_likeness(text, wording) for wording in wordings][:count]
    return scores.index(max(scores)) if scores else 0


def _likeness(one: str, other: str) -> float:
    return difflib.SequenceMatcher(None, _words(one), _words(other)).ratio()


def _mostly_in(part: str, whole: str) -> bool:
    words, held = _words(part), set(_words(whole))
    return bool(words) and sum(word in held for word in words) / len(words) >= _MOSTLY


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())
