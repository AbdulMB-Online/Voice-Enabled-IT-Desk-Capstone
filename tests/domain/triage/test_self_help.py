import pytest
from support.book import real_book
from support.triage import ANA, CONFIG, ticket

from deskagent.contracts import (
    Article,
    AttemptResult,
    HandoffReason,
    NoteAction,
    Outcome,
    Service,
    StepTried,
    StepWanted,
    TicketAction,
    TicketState,
    TicketType,
)
from deskagent.domain.triage.self_help import (
    SelfHelpCase,
    decide_existing,
    decide_self_help,
    open_problem_tickets,
)

SERVICE = Service.model_validate(
    {"service_id": "SVC-1", "name": "Huddle", "owner_group": "GRP-NETWORK", "depends_on": []}
)
ARTICLE = Article.model_validate(
    {
        "kb_id": "KB-1",
        "title": "Huddle: no sound",
        "service_id": "SVC-1",
        "status": "current",
        "text": "Applies to: laptops on the Harbor image.\nSteps:\n1. One.\n2. Two.\n",
    }
)


def tried(*results: AttemptResult, article: str = "KB-1") -> tuple[StepTried, ...]:
    return tuple(
        StepTried(article_id=article, step=number, result=result)
        for number, result in enumerate(results, start=1)
    )


def case(article: Article | None = ARTICLE, steps: tuple[StepTried, ...] = ()) -> SelfHelpCase:
    return SelfHelpCase(
        need_number=1,
        facts_revision=1,
        caller=ANA,
        service=SERVICE,
        article=article,
        tried=steps,
        deadline=None,
    )


def ticket_write(state: TicketState, group: str, article: str | None) -> TicketAction:
    return TicketAction(
        type=TicketType.INCIDENT,
        requester_id=ANA,
        subject_id="SVC-1",
        assignee_group=group,
        state=state,
        article_id=article,
    )


@pytest.mark.parametrize(
    ("steps", "wanted"),
    [
        ((), 1),
        (tried(AttemptResult.STILL_FAILING), 2),
        (tried(AttemptResult.FIXED, article="KB-9"), 1),
    ],
)
def test_decide_self_help_steps_left_asks_for_the_next_one(
    steps: tuple[StepTried, ...], wanted: int
) -> None:
    decision = decide_self_help(case(steps=steps), real_book(), CONFIG)

    assert decision.wanted == StepWanted(article_id="KB-1", step=wanted)


def test_decide_self_help_fixed_records_a_resolved_ticket_for_the_desk() -> None:
    decision = decide_self_help(case(steps=tried(AttemptResult.FIXED)), real_book(), CONFIG)

    expected = ticket_write(TicketState.RESOLVED_FIRST_CONTACT, "GRP-DESK", "KB-1")
    assert (decision.outcome, decision.write) == (Outcome.RESOLVED_SELF_HELP, expected)


def test_decide_self_help_every_step_failed_opens_a_ticket_for_the_services_group() -> None:
    steps = tried(AttemptResult.STILL_FAILING, AttemptResult.STILL_FAILING)

    decision = decide_self_help(case(steps=steps), real_book(), CONFIG)

    expected = ticket_write(TicketState.OPEN, "GRP-NETWORK", "KB-1")
    assert (decision.outcome, decision.write) == (Outcome.ROUTE_SPECIALIST, expected)


@pytest.mark.parametrize(
    "steps",
    [
        tried(AttemptResult.COULD_NOT_TRY),
        tried(AttemptResult.STILL_FAILING, AttemptResult.COULD_NOT_TRY),
    ],
    ids=["the first", "a later one"],
)
def test_decide_self_help_step_that_could_not_be_tried_opens_a_ticket_for_the_services_group(
    steps: tuple[StepTried, ...],
) -> None:
    decision = decide_self_help(case(steps=steps), real_book(), CONFIG)

    expected = ticket_write(TicketState.OPEN, "GRP-NETWORK", "KB-1")
    assert (decision.outcome, decision.write) == (Outcome.ROUTE_SPECIALIST, expected)


def test_decide_self_help_fix_that_did_not_last_asks_for_the_next_step() -> None:
    steps = tried(AttemptResult.FIXED) + tried(AttemptResult.STILL_FAILING)

    decision = decide_self_help(case(steps=steps), real_book(), CONFIG)

    assert decision.wanted == StepWanted(article_id="KB-1", step=2)


def test_decide_self_help_no_article_fits_opens_a_ticket_without_one() -> None:
    decision = decide_self_help(case(article=None), real_book(), CONFIG)

    assert decision.write == ticket_write(TicketState.OPEN, "GRP-NETWORK", None)


def test_decide_self_help_no_answer_to_a_step_hands_off() -> None:
    decision = decide_self_help(case(steps=tried(AttemptResult.NO_ANSWER)), real_book(), CONFIG)

    assert decision.reason is HandoffReason.NO_RESPONSE


def test_decide_self_help_article_with_no_readable_steps_hands_off() -> None:
    unreadable = ARTICLE.model_copy(update={"text": "no steps"})

    decision = decide_self_help(case(article=unreadable), real_book(), CONFIG)

    assert decision.reason is HandoffReason.CANNOT_DECIDE


def test_decide_self_help_blocked_rule_hands_off() -> None:
    book = real_book(reword=("DESK-TRIAGE-2026", "5"))

    decision = decide_self_help(case(), book, CONFIG)

    assert decision.reason is HandoffReason.CANNOT_DECIDE


@pytest.mark.parametrize(
    ("change", "kept"),
    [
        ({}, True),
        ({"state": "closed"}, False),
        ({"type": TicketType.REQUEST}, False),
        ({"subject_id": "SVC-2"}, False),
        ({"requester_id": "EMP-2"}, False),
    ],
)
def test_open_problem_tickets_keeps_only_the_callers_open_incidents_on_the_subject(
    change: dict[str, object], kept: bool
) -> None:
    found = ticket(subject="SVC-1", state="open").model_copy(
        update={"type": TicketType.INCIDENT} | change
    )

    assert open_problem_tickets((found,), ANA, "SVC-1", CONFIG) == ((found,) if kept else ())


def test_decide_existing_one_ticket_proposes_a_note_on_it() -> None:
    decision = decide_existing(case(), (ticket("IT-7"),), real_book(), declined=False)

    assert decision.write == NoteAction(ticket_ref="IT-7")


def test_decide_existing_declined_note_gives_the_status_only() -> None:
    decision = decide_existing(case(), (ticket("IT-7"),), real_book(), declined=True)

    assert (decision.outcome, decision.write) == (Outcome.STATUS_ONLY, None)


def test_decide_existing_two_tickets_hands_off() -> None:
    both = (ticket("IT-7"), ticket("IT-8"))

    decision = decide_existing(case(), both, real_book(), declined=False)

    assert decision.reason is HandoffReason.CANNOT_DECIDE
