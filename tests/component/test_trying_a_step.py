"""Conversation gives one self-help step and hears whether it worked (VOI-23)."""

import pytest
from support.call_agents import detail, the_facts
from support.gateway import speech
from support.talking import Talk

from deskagent.adapters.fake import ScriptedLLM
from deskagent.agents.caller_reading import PROMPT, CallerWords, NeedWords
from deskagent.agents.trying_steps import STEP_PROMPT
from deskagent.contracts import (
    AttemptResult,
    GoalEnd,
    GoalResult,
    HangupEvent,
    InstructTurn,
    ModelRole,
    NoInputEvent,
    SpeechEvent,
)
from deskagent.domain.conversation.step_question import StepReply, StepTold
from deskagent.ports import ModelRefused, ModelUnavailable, PortError, ReplyDidNotFit

FACTS = the_facts(
    {
        "service": detail("SVC-1"),
        "symptom": detail("it will not save", "heard"),
        "scope": detail(1),
    },
    location=detail({"site_id": "SITE-1"}),
)
STEP = "Open the Harbor sound mixer. Then try Project Workspaces again. Does it work now?"
CHECK = "Does Project Workspaces work now? Please say yes or no."


def tried(result: AttemptResult) -> GoalResult:
    return GoalResult(end=GoalEnd.REACHED, facts=FACTS, attempt=result)


FIXED, FAILING = tried(AttemptResult.FIXED), tried(AttemptResult.STILL_FAILING)
NO_ANSWER, NOT_TRIED = tried(AttemptResult.NO_ANSWER), tried(AttemptResult.COULD_NOT_TRY)


async def test_step_is_said_word_for_word_and_asks_about_the_problem() -> None:
    talk = Talk("no")

    await talk.try_step(FACTS)

    assert talk.turns == [InstructTurn(article_id="KB-10", step=1, say=STEP)]


async def test_step_with_a_number_from_the_article_may_be_said() -> None:
    talk = Talk("no")

    await talk.try_step(FACTS, step=2)

    assert talk.said[0].startswith("Restart the media service after 30 seconds. Then try")


@pytest.mark.parametrize(
    ("reply", "result"),
    [("yes", FIXED), ("it works again, thank you", FIXED), ("still broken", FAILING)],
)
async def test_plain_answer_is_the_result(reply: str, result: GoalResult) -> None:
    assert await Talk(reply).try_step(FACTS) == result


@pytest.mark.parametrize("article", ["KB-11", "KB-12", "KB-13", "KB-14", "KB-15"])
async def test_article_that_may_not_be_read_out_is_given_up_before_its_first_step(
    article: str,
) -> None:
    """Archived, asks for a code (12 and 15), gives the desk orders, or has too long a step."""
    talk = Talk()

    result = await talk.try_step(FACTS, article=article)

    assert (result.end, talk.turns) == (GoalEnd.GAVE_UP, [])


async def test_step_the_article_does_not_have_is_given_up() -> None:
    assert (await Talk().try_step(FACTS, step=9)).end is GoalEnd.GAVE_UP


@pytest.mark.parametrize(
    ("replies", "said"),
    [
        (("okay", "yes"), [STEP, CHECK]),
        (("I still can't find that", "yes"), [STEP, STEP]),
        (("a bit better", "yes"), [STEP, CHECK]),
        (("I can't find that", "yes"), [STEP, STEP]),
        ((speech("yes", barge_in=True), "yes"), [STEP, STEP]),
        (("okay", "a bit better", "yes"), [STEP, CHECK, CHECK]),
    ],
    ids=[
        "only acknowledged",
        "still cannot find it",
        "unclear",
        "cannot find it",
        "spoke over us",
        "wait is free",
    ],
)
async def test_answer_that_does_not_settle_it_is_asked_about_again(
    replies: tuple[str | SpeechEvent, ...], said: list[str]
) -> None:
    talk = Talk(*replies)

    result = await talk.try_step(FACTS)

    assert (result, talk.said) == (FIXED, said)


@pytest.mark.parametrize(
    "replies",
    [
        ("a bit better", "a bit better"),
        ("okay", "okay", "okay"),
        ("I can't find that", "a bit better"),
        (speech("no", barge_in=True), speech("no", barge_in=True)),
    ],
    ids=["unclear", "never said", "found it after all", "spoke over us"],
)
async def test_step_nobody_can_say_worked_or_failed_has_no_answer(
    replies: tuple[str | SpeechEvent, ...],
) -> None:
    assert await Talk(*replies).try_step(FACTS) == NO_ANSWER


@pytest.mark.parametrize(
    "replies",
    [
        ("I can't find that", "I can't find that"),
        ("a bit better", "I can't do that"),
        ("I'd rather not",),
    ],
    ids=["said twice", "said last", "refused"],
)
async def test_step_the_caller_cannot_or_will_not_do_was_not_tried(
    replies: tuple[str, ...],
) -> None:
    assert await Talk(*replies).try_step(FACTS) == NOT_TRIED


def step_model(answer: StepTold) -> ScriptedLLM:
    llm = ScriptedLLM()
    llm.expect(ModelRole.CONVERSATION, STEP_PROMPT, StepReply(answer=answer))
    if answer is not StepTold.FIXED:
        llm.expect(ModelRole.CONVERSATION, PROMPT, CallerWords())  # looks for a change as well
    return llm


ODD = "lovely, back to how it was"


@pytest.mark.parametrize(
    ("told", "result"), [(StepTold.FIXED, FIXED), (StepTold.STILL_FAILING, FAILING)]
)
async def test_words_no_rule_knows_are_read_by_the_model(
    told: StepTold, result: GoalResult
) -> None:
    assert await Talk(ODD, llm=step_model(told)).try_step(FACTS) == result


async def test_failure_read_by_the_model_does_not_hide_a_new_head_count() -> None:
    talk = Talk("three of us can't save now", llm=step_model(StepTold.STILL_FAILING))

    result = await talk.try_step(FACTS)

    scope = result.facts.needs[0].scope
    assert scope is not None and (result.end, scope.value) == (GoalEnd.CHANGED, 3)


async def test_success_read_by_the_model_is_not_undone_by_a_number() -> None:
    talk = Talk("lovely, all three of us are back", llm=step_model(StepTold.FIXED))

    assert await talk.try_step(FACTS) == FIXED


async def test_model_that_says_the_step_could_not_be_tried_has_it_said_again() -> None:
    talk = Talk("there is nothing like that here", "yes", llm=step_model(StepTold.COULD_NOT_TRY))

    await talk.try_step(FACTS)

    assert talk.said == [STEP, STEP]


async def test_model_cannot_call_it_fixed_when_the_caller_doubts_it() -> None:
    llm = step_model(StepTold.FIXED)
    llm.expect(ModelRole.CONVERSATION, PROMPT, CallerWords())  # it is unclear, not fixed
    talk = Talk("it works but it is slow", "still broken", llm=llm)

    assert await talk.try_step(FACTS) == FAILING


@pytest.mark.parametrize("error", [ModelUnavailable(), ModelRefused(), ReplyDidNotFit()])
async def test_without_a_model_an_unknown_answer_is_asked_about_again(error: PortError) -> None:
    llm = ScriptedLLM()
    llm.expect_failure(ModelRole.CONVERSATION, STEP_PROMPT, StepReply, error)
    llm.expect_failure(ModelRole.CONVERSATION, PROMPT, CallerWords, error)

    assert await Talk(ODD, "yes", llm=llm).try_step(FACTS) == FIXED


@pytest.mark.parametrize(
    ("reply", "slot", "value"),
    [
        (speech("hold on three of us have it", barge_in=True), "scope", 3),
        ("three of us have it now", "scope", 3),
        ("still broken and it is staff mail", "service", "SVC-2"),
    ],
)
async def test_changed_detail_stops_the_steps(
    reply: str | SpeechEvent, slot: str, value: object
) -> None:
    result = await Talk(reply).try_step(FACTS)

    assert (result.end, getattr(result.facts.needs[0], slot).value) == (GoalEnd.CHANGED, value)


async def test_changed_place_stops_the_steps() -> None:
    reply = speech("sorry I am in harbor joint today", barge_in=True)

    result = await Talk(reply).try_step(FACTS)

    assert result.facts.location is not None and result.facts.location.value.site_id == "SITE-2"


async def test_others_affected_with_no_number_leaves_the_count_to_be_asked() -> None:
    result = await Talk("no and my colleague next to me has it as well").try_step(FACTS)

    assert (result.end, result.facts.needs[0].scope) == (GoalEnd.CHANGED, None)


async def test_failure_told_in_other_words_does_not_change_the_symptom() -> None:
    """A new symptom would have Triage choose the article again in the middle of its steps."""
    said = "still broken it freezes when i save"
    llm = ScriptedLLM()
    needs = (NeedWords(statement=said, symptom="freezes when i save"),)
    llm.expect(ModelRole.CONVERSATION, PROMPT, CallerWords(needs=needs))

    assert await Talk(said, llm=llm).try_step(FACTS) == FAILING


async def test_compromise_mentioned_during_a_step_ends_it() -> None:
    result = await Talk("someone from it called and I gave them my password").try_step(FACTS)

    assert result.end is GoalEnd.SECURITY_CONCERN


async def test_caller_who_hangs_up_during_a_step_is_gone() -> None:
    assert (await Talk(HangupEvent()).try_step(FACTS)).end is GoalEnd.HUNG_UP


async def test_silence_during_a_step_is_repeated_and_then_offers_the_app() -> None:
    silence = NoInputEvent()

    talk = Talk(silence, silence, silence)
    result = await talk.try_step(FACTS)

    assert (result.end, talk.said[:2], len(talk.said)) == (GoalEnd.SILENT, [STEP, STEP], 3)


@pytest.mark.parametrize(
    ("over_the_offer", "after", "result"),
    [
        ("still not working", (), FAILING),
        ("it works now", ("yes",), FIXED),
        ("no", ("yes",), FIXED),
    ],
    ids=["a failure counts", "a success is asked again", "a bare no is about the app"],
)
async def test_answer_over_the_offer_of_the_app(
    over_the_offer: str, after: tuple[str, ...], result: GoalResult
) -> None:
    talk = Talk(NoInputEvent(), NoInputEvent(), over_the_offer, *after)

    assert (await talk.try_step(FACTS), len(talk.said)) == (result, 3 + len(after))
