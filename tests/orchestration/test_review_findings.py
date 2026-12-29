"""What the review of VOI-24 found: each test failed before its fix."""

import asyncio
from dataclasses import replace

from support.book import real_book
from support.call_agents import detail, handoff, proceed, the_facts
from support.calls import CallTest
from support.faults import Faulty
from support.limits import limits
from support.timing import ManualTimer
from test_call_citations import Drafts

from deskagent.contracts import (
    AttemptResult,
    GoalEnd,
    GoalResult,
    HandoffReason,
    NeedMore,
    Outcome,
    StepWanted,
)
from deskagent.ports import WriteAnswerLost


async def note_of(test: CallTest) -> str:
    return (await test.work()).note


def two_needs(*decisions: object, **facts: object) -> CallTest:
    first = facts.pop("first", {})
    second = facts.pop("second", {})
    return CallTest(facts=the_facts(first, second), decisions=decisions)


async def test_call_note_of_a_refused_need_sharing_a_queue_names_no_ticket() -> None:
    test = two_needs(
        handoff(HandoffReason.CANNOT_DECIDE),
        handoff(HandoffReason.NOT_AUTHORIZED),
        second={"ticket_ref": detail("IT-2002")},
    )

    assert "IT-2002" not in await note_of(test)


async def test_call_note_names_no_ticket_that_was_never_checked() -> None:
    facts = the_facts({"ticket_ref": detail("IT-2002")})
    test = CallTest(facts=facts, decisions=(RuntimeError(),))

    assert "IT-2002" not in await note_of(test)


async def test_call_note_labels_every_need_but_the_reported_one() -> None:
    # The second need writes, so it is the one reported.
    test = two_needs(
        proceed(write=None, outcome=Outcome.STATUS_ONLY, reference="IT-1001"),
        proceed(outcome=Outcome.UPDATE_EXISTING),
    )

    note = await note_of(test)

    assert note.split(" Also raised: ")[1].startswith("The caller was given the current status")


async def test_call_drafted_note_still_says_a_handoff_was_not_confirmed() -> None:
    facts = the_facts({"service": detail("SVC-1")})
    test = CallTest(facts=facts, decisions=(handoff(),))
    handoffs = Faulty(test.service.handoffs, hand_off=[WriteAnswerLost()])
    test.service = replace(test.service, handoffs=handoffs)
    test.summaries = Drafts("The drafted account of the call.")

    note = await note_of(test)

    assert "could not be confirmed" in note


async def test_call_drafted_note_keeps_the_reference_and_next_owner() -> None:
    test = CallTest()
    test.summaries = Drafts("The drafted account of the call.")

    note = await note_of(test)

    assert " Reference: IT-1001. Next owner: GRP-ACCESS." in note


def tried_then_handed_off() -> CallTest:
    step = NeedMore(need_number=1, facts_revision=1, wanted=StepWanted(article_id="KB-1", step=1))
    failing = lambda goal, facts: GoalResult(  # noqa: E731
        end=GoalEnd.REACHED, facts=facts, attempt=AttemptResult.STILL_FAILING
    )
    return CallTest(
        facts=the_facts({}, {"service": detail("SVC-1")}),
        steps=(failing,),
        decisions=(step, proceed(write=None), handoff()),
    )


async def test_call_handoff_reports_no_step_tried_for_another_need() -> None:
    test = tried_then_handed_off()

    await test.work()

    assert "Steps tried" not in test.world.desk.writes[0].text


async def test_call_note_says_when_a_later_needs_facts_never_reached_the_queue() -> None:
    test = two_needs(handoff(), handoff(), second={"service": detail("SVC-1")})

    assert "the queue already had a handoff" in await note_of(test)


async def test_call_that_cannot_read_a_source_in_time_keeps_its_policy_quote() -> None:
    decision = proceed(
        write=None,
        outcome=Outcome.LINK_INCIDENT,
        reference="INC-100",
        rules=(real_book().rule("triage.3"),),
    )
    test = CallTest(decisions=(decision,), settings=limits(quote_seconds=3))
    test.timer = ManualTimer()  # the limit is reached at once, with no real waiting

    async def never(*_: object) -> None:
        await asyncio.Event().wait()

    test.service.incidents.incident = never  # type: ignore[method-assign]

    entry = await asyncio.wait_for(test.work(), timeout=5)

    assert [c.source_id for c in entry.citations] == ["DESK-TRIAGE-2026"]


async def test_call_with_two_needs_keeps_the_template() -> None:
    test = two_needs(proceed(write=None), proceed(write=None))
    test.summaries = Drafts("The drafted account of the call.")

    assert "drafted account" not in await note_of(test)
