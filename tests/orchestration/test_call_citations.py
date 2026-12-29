"""The entry quotes what decided the call, read back through the desk's own guarded ports."""

import pytest
from support.book import real_book
from support.call_agents import detail, handoff, proceed, the_facts
from support.calls import CallTest
from support.models_down import Without

from deskagent.adapters.fake import ScriptedLLM
from deskagent.agents.summary import SummaryWriter, load_summary_config
from deskagent.contracts import CallCheckpoint, HandoffReason, ModelRole, Outcome, TicketStatus
from deskagent.guardrails.handoff_texts import HANDOFF_TEXTS


async def test_call_entry_quotes_the_policy_of_its_decision() -> None:
    decision = proceed(write=None, rules=(real_book().rule("records.1"),))

    entry = await CallTest(decisions=(decision,)).work()

    assert [citation.source_id for citation in entry.citations] == ["DESK-RECORDS-2026"]


async def test_call_entry_of_a_linked_report_quotes_the_incident() -> None:
    decision = proceed(
        write=None,
        outcome=Outcome.LINK_INCIDENT,
        reference="INC-100",
        rules=(real_book().rule("triage.3"),),
    )
    test = CallTest(decisions=(decision,))

    entry = await test.work()

    assert [c.source_id for c in entry.citations] == ["DESK-TRIAGE-2026", "INC-100"]


async def test_call_entry_of_an_incident_that_cannot_be_read_keeps_its_policy() -> None:
    decision = proceed(
        write=None,
        outcome=Outcome.LINK_INCIDENT,
        reference="INC-999",
        rules=(real_book().rule("triage.3"),),
    )

    entry = await CallTest(decisions=(decision,)).work()

    assert [c.source_id for c in entry.citations] == ["DESK-TRIAGE-2026"]


async def test_call_entry_of_a_reasoned_handoff_quotes_its_policy() -> None:
    test = CallTest(decisions=(handoff(HandoffReason.VERIFICATION_DENIED),))

    entry = await test.work()

    assert [c.source_id for c in entry.citations] == ["DESK-AUTH-2026"]


async def test_call_record_text_gives_the_status_of_the_ticket_it_adds_to() -> None:
    status = TicketStatus(ticket_ref="IT-1001", state="pending_owner", owner="GRP-ACCESS")
    test = CallTest(decisions=(proceed(ticket_status=status),))

    await test.work()

    assert test.world.desk.writes[0].text.endswith(
        " Ticket status: pending owner, with GRP-ACCESS."
    )


async def test_call_handoff_text_carries_the_confirmed_facts() -> None:
    facts = the_facts({"service": detail("SVC-1")})
    test = CallTest(facts=facts, decisions=(handoff(),))

    await test.work()

    assert test.world.desk.writes[0].text.endswith(" Confirmed with the caller: service SVC-1.")


async def test_call_handoff_the_orchestrator_makes_carries_the_facts() -> None:
    facts = the_facts({"service": detail("SVC-1")})
    test = CallTest(facts=facts, decisions=(RuntimeError(),))

    await test.work()

    assert test.world.desk.writes[0].text.endswith(" Confirmed with the caller: service SVC-1.")


async def test_call_handoff_about_a_guarded_record_keeps_the_fixed_sentence() -> None:
    facts = the_facts({"service": detail("SVC-1")})
    test = CallTest(facts=facts, decisions=(handoff(HandoffReason.NOT_AUTHORIZED),))

    await test.work()

    assert test.world.desk.writes[0].text == HANDOFF_TEXTS[HandoffReason.NOT_AUTHORIZED]


class Drafts:
    """Stands in for the summary writer."""

    def __init__(self, answer: str | Exception | None) -> None:
        self._answer = answer

    async def draft(self, call_id: str, lines: object) -> str | None:
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._answer


async def test_call_entry_takes_the_drafted_summary() -> None:
    test = CallTest()
    test.summaries = Drafts("The drafted account of the call.")

    entry = await test.work()

    assert entry.note.endswith(" The drafted account of the call.")


async def test_call_drafted_summary_is_what_is_kept() -> None:
    test = CallTest()
    test.summaries = Drafts("The drafted account of the call.")

    entry = await test.work()

    assert await test.checkpoints.all() == (
        CallCheckpoint(call_id=test.world.call_id, entry=entry, closed=True),
    )


@pytest.mark.parametrize("answer", [None, RuntimeError()], ids=["refused", "broken"])
async def test_call_without_a_draft_keeps_the_template(answer: Exception | None) -> None:
    facts = the_facts({"service": detail("SVC-1")})
    test = CallTest(facts=facts, decisions=(handoff(),))
    test.summaries = Drafts(answer)

    entry = await test.work()

    assert " Confirmed with the caller: service SVC-1." in entry.note


async def test_call_with_every_summary_model_down_keeps_the_template() -> None:
    facts = the_facts({"service": detail("SVC-1")})
    test = CallTest(facts=facts, decisions=(handoff(),))
    models = Without(ModelRole.SUMMARY, ScriptedLLM())
    test.summaries = SummaryWriter(models, load_summary_config())

    entry = await test.work()

    assert " Confirmed with the caller: service SVC-1." in entry.note
