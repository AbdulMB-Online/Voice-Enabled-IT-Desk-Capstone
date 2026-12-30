"""The call summary built by code, and the numbered lines a model may write one from."""

from datetime import datetime

import pytest
from support.call_agents import detail, the_facts

from deskagent.contracts import (
    Agent,
    AttemptResult,
    CaseType,
    CorrectionStep,
    HandoffReason,
    HandoffStep,
    IncidentMatchStep,
    InstructStep,
    LookupStep,
    Outcome,
    ReadBackStep,
    RecordKind,
    ResolutionStep,
    Slot,
    StepDetail,
    StepKind,
    StepResult,
    WriteKind,
    WriteStep,
)
from deskagent.domain.call.report import NeedResult
from deskagent.domain.call.summary import log_lines, template_details

FACTS = the_facts({"service": detail("SVC-1"), "ticket_ref": detail("IT-1001")})


def step(seq: int, detail_: StepDetail) -> ResolutionStep:
    return ResolutionStep(
        seq=seq,
        at=datetime(2026, 9, 3),
        actor=Agent.CONVERSATION,
        detail=detail_,
        result=StepResult.OK,
    )


def read_back(seq: int, slot: Slot) -> ResolutionStep:
    return step(seq, ReadBackStep(kind=StepKind.READ_BACK, slot=slot))


TRIED = step(
    3,
    InstructStep(
        kind=StepKind.INSTRUCT, article_id="KB-1", step=1, test=AttemptResult.STILL_FAILING
    ),
)


def result(**more: object) -> NeedResult:
    given = {"outcome": Outcome.UPDATE_EXISTING, "case_type": CaseType.STATUS_FOLLOWUP} | more
    return NeedResult(**given)  # type: ignore[arg-type]


def details(one: NeedResult) -> str:
    return template_details(((1, one),), FACTS, lambda _: (TRIED,))


def test_template_details_give_facts_reference_owner_and_steps() -> None:
    assert details(result(reference="IT-1001", next_owner="GRP-ACCESS")) == (
        " Confirmed with the caller: service SVC-1. Steps tried: the first did not fix it."
        " Reference: IT-1001. Next owner: GRP-ACCESS."
    )


def test_template_details_of_a_guarded_matter_give_no_facts() -> None:
    guarded = result(outcome=Outcome.SECURE_HANDOFF, reason=HandoffReason.NOT_AUTHORIZED)

    assert "Confirmed" not in details(guarded)


def test_template_details_of_a_second_need_say_how_it_ended() -> None:
    results = (
        (1, result()),
        (2, result(outcome=Outcome.NEW_REQUEST, reference="IT-2", wrote=True)),
    )

    assert " Also raised: The caller's update was added" in template_details(
        results, FACTS, lambda _: ()
    )


def test_log_lines_keep_each_steps_number() -> None:
    lines = log_lines(FACTS, (read_back(2, Slot.SERVICE), TRIED), tickets=frozenset())

    assert [(line.number, line.text) for line in lines] == [
        (2, "Confirmed the service: SVC-1."),
        (3, "Article step: the first did not fix it."),
    ]


def instructed(seq: int, result: AttemptResult) -> ResolutionStep:
    return step(seq, InstructStep(kind=StepKind.INSTRUCT, article_id="KB-1", step=1, test=result))


def test_log_lines_leave_out_a_result_the_caller_took_back() -> None:
    steps = (instructed(1, AttemptResult.FIXED), instructed(2, AttemptResult.STILL_FAILING))

    assert [line.number for line in log_lines(FACTS, steps, tickets=frozenset())] == [2]


def test_log_lines_say_that_a_step_was_not_tried() -> None:
    steps = (instructed(1, AttemptResult.COULD_NOT_TRY),)

    (line,) = log_lines(FACTS, steps, tickets=frozenset())

    assert line.text == "Article step not tried: the first."


def test_log_lines_leave_out_lookups() -> None:
    lookup = step(
        1, LookupStep(kind=StepKind.LOOKUP, record=RecordKind.EMPLOYEE, record_id="EMP-1")
    )

    assert log_lines(FACTS, (lookup,), tickets=frozenset()) == ()


def test_log_lines_never_give_an_employee_number() -> None:
    assert log_lines(FACTS, (read_back(1, Slot.EMPLOYEE_ID),), tickets=frozenset()) == ()


def test_log_lines_without_authority_name_no_ticket() -> None:
    assert log_lines(FACTS, (read_back(1, Slot.TICKET_REF),), tickets=frozenset()) == ()


@pytest.mark.parametrize(
    ("made", "text"),
    [
        (
            CorrectionStep(kind=StepKind.CORRECTION, slot=Slot.SERVICE),
            "The caller corrected the service.",
        ),
        (
            IncidentMatchStep(
                kind=StepKind.INCIDENT_MATCH,
                incident_ref="INC-1",
                component=True,
                site=True,
                symptom=True,
                open_at_call=True,
            ),
            "The problem matched incident INC-1.",
        ),
        (
            WriteStep(kind=StepKind.WRITE, write=WriteKind.NOTE, reference="IT-1001"),
            "Recorded a note: IT-1001.",
        ),
        (HandoffStep(kind=StepKind.HANDOFF, queue="Q-1"), "Handed off to Q-1."),
    ],
    ids=["correction", "incident_match", "write", "handoff"],
)
def test_log_lines_say_what_each_step_was(made: StepDetail, text: str) -> None:
    (line,) = log_lines(FACTS, (step(1, made),), tickets=frozenset())

    assert line.text == text
