"""How a trace event becomes a span in Phoenix, and which ID it gets.

Decisions: docs/adr/phoenix-traces.md.
"""

from datetime import datetime, timedelta

import pytest

from deskagent.contracts import (
    Agent,
    CallId,
    GraphTrace,
    GuardTrace,
    ModelRole,
    ModelTrace,
    ReplyTimeTrace,
    RequestTrace,
    ResilienceEvent,
    ResilienceTrace,
    StepTrace,
    TraceDetail,
    TraceEvent,
    TurnTrace,
    UnreadPart,
    UnreadTrace,
)
from deskagent.contracts.enums import Outcome, StepKind, StepResult
from deskagent.contracts.steps import CriticReviewStep, DecisionStep, ResolutionStep
from deskagent.contracts.traces import SkippedModel
from deskagent.observability.phoenix_spans import (
    OUTSIDE_CALLS,
    Kind,
    Label,
    RunSpans,
    Span,
    block_span_id,
    call_span,
    call_span_id,
    checker_labels,
    event_span,
    event_span_id,
    project_name,
    run_span,
    run_span_id,
    run_spans,
    trace_id,
)
from deskagent.ports import ModelText

TEXT_FIELDS = ("input", "output", "llm")
LLM_NUMBERS = {
    "llm.model_name": "model-one",
    "llm.prompt_template.version": "v5",
    "llm.token_count.prompt": 120,
    "llm.token_count.completion": 30,
    "llm.token_count.total": 150,
}
AT = datetime(2026, 3, 2, 9, 30)
RUN, OTHER_RUN = "a" * 32, "b" * 32
CALL, OTHER_CALL = CallId("CALL-B001"), CallId("CALL-B002")
GUARD = GuardTrace(guard="confirmation", reason="no_yes")
UNREAD = UnreadTrace(record="kb", part=UnreadPart.STEPS, record_id="KB-1")
MODEL = ModelTrace(
    role=ModelRole.CRITIC,
    prompt="review",
    prompt_version="v5",
    prompt_hash="abc123",
    model="model-one",
    skipped=(SkippedModel(model="model-zero", reason="timeout"),),
    input_tokens=120,
    output_tokens=30,
)
NO_MODEL = MODEL.model_copy(update={"model": None})


def step(detail: object) -> StepTrace:
    return StepTrace(
        step=ResolutionStep(
            seq=3,
            at=AT,
            actor=Agent.TRIAGE,
            detail=detail,
            evidence_ids=("KB-1001",),
            result=StepResult.OK,
        )
    )


DECISION = step(
    DecisionStep(
        kind=StepKind.DECISION, outcome=Outcome.STATUS_ONLY, rule_ids=("TRIAGE-3", "TRIAGE-4")
    )
)
CRITIC_NO = step(CriticReviewStep(kind=StepKind.CRITIC_REVIEW, approved=False))


def event(
    detail: TraceDetail = GUARD, call: CallId | None = CALL, took: int | None = None
) -> TraceEvent:
    return TraceEvent(call_id=call, client=Agent.TRIAGE, at=AT, duration_ms=took, detail=detail)


def request(result: str) -> RequestTrace:
    return RequestTrace(operation="GET:/tickets/{id}", result=result, record_id="TKT-1001")


def breaker(happened: ResilienceEvent) -> ResilienceTrace:
    attempt = 2 if happened is ResilienceEvent.RETRY else None
    return ResilienceTrace(dependency="service", event=happened, attempt=attempt)


def test_event_span_id_is_the_same_for_the_same_run_and_position() -> None:
    assert event_span_id(RUN, 7) == event_span_id(RUN, 7)


def test_event_span_id_differs_for_the_same_event_at_another_position() -> None:
    assert event_span(RUN, 7, event()).span_id != event_span(RUN, 8, event()).span_id


def test_event_span_id_differs_for_the_same_position_in_another_run() -> None:
    assert event_span_id(RUN, 7) != event_span_id(OTHER_RUN, 7)


def test_event_span_id_never_equals_a_call_span_id_of_its_run() -> None:
    assert event_span_id(RUN, 1) not in {call_span_id(RUN, CALL), run_span_id(RUN)}


@pytest.mark.parametrize(
    ("made", "size"),
    [
        (event_span_id(RUN, 0), 8),
        (call_span_id(RUN, CALL), 8),
        (run_span_id(RUN), 8),
        (trace_id(RUN, CALL), 16),
        (trace_id(RUN, None), 16),
    ],
)
def test_ids_have_the_size_opentelemetry_asks_for(made: bytes, size: int) -> None:
    assert len(made) == size


def test_trace_id_differs_for_another_call() -> None:
    assert trace_id(RUN, CALL) != trace_id(RUN, OTHER_CALL)


def test_trace_id_differs_for_the_same_call_in_another_run() -> None:
    assert trace_id(RUN, CALL) != trace_id(OTHER_RUN, CALL)


def test_event_span_is_in_the_trace_of_its_call() -> None:
    assert event_span(RUN, 3, event()).trace_id == trace_id(RUN, CALL)


def test_event_span_is_a_child_of_its_call_span() -> None:
    assert event_span(RUN, 3, event()).parent_id == call_span_id(RUN, CALL)


def test_event_span_outside_any_call_is_in_the_trace_of_the_run() -> None:
    assert event_span(RUN, 3, event(call=None)).trace_id == trace_id(RUN, None)


def test_event_span_outside_any_call_is_a_child_of_the_run_span() -> None:
    assert event_span(RUN, 3, event(call=None)).parent_id == run_span_id(RUN)


def test_call_span_has_the_id_its_events_name_as_their_parent() -> None:
    assert call_span(RUN, CALL, AT, AT).span_id == event_span(RUN, 0, event()).parent_id


def test_call_span_is_the_root_of_its_trace() -> None:
    assert call_span(RUN, CALL, AT, AT).parent_id is None


def test_call_span_is_named_for_the_call() -> None:
    assert call_span(RUN, CALL, AT, AT).name == "CALL-B001"


def test_call_span_lasts_from_the_first_event_to_the_end_of_the_last() -> None:
    made = call_span(RUN, CALL, AT, AT + timedelta(seconds=12))

    assert (made.start, made.end) == (AT, AT + timedelta(seconds=12))


def test_run_span_is_the_root_its_events_name_as_their_parent() -> None:
    made = run_span(RUN, AT, AT)

    assert (made.span_id, made.parent_id, made.trace_id) == (
        run_span_id(RUN),
        None,
        trace_id(RUN, None),
    )


@pytest.mark.parametrize(
    ("detail", "name", "kind"),
    [
        (GUARD, "guard confirmation", Kind.GUARDRAIL),
        (UNREAD, "unread kb steps", Kind.CHAIN),
        (MODEL, "model critic", Kind.LLM),
        (request("200"), "request GET:/tickets/{id}", Kind.TOOL),
        (GraphTrace(operation="dependencies", record_id="CMP-1"), "graph dependencies", Kind.TOOL),
        (breaker(ResilienceEvent.RETRY), "service retry", Kind.CHAIN),
        (DECISION, "step decision", Kind.CHAIN),
        (TurnTrace(act="ask", slot="action", words=12), "turn ask", Kind.CHAIN),
        (ReplyTimeTrace(reply_ms=900), "reply time", Kind.CHAIN),
    ],
)
def test_event_span_is_named_and_sorted_by_what_happened(
    detail: TraceDetail, name: str, kind: Kind
) -> None:
    made = event_span(RUN, 0, event(detail))

    assert (made.name, made.kind) == (name, kind)


@pytest.mark.parametrize(
    ("detail", "failed"),
    [
        (request("200"), False),
        (request("403"), False),  # a documented refusal: the service answered
        (request("429"), False),
        (request("503"), True),
        (request("504"), True),
        (request("no_answer"), True),
        (MODEL, False),
        (NO_MODEL, True),
        (breaker(ResilienceEvent.OPENED), True),
        (breaker(ResilienceEvent.RETRY), False),
        (breaker(ResilienceEvent.REFUSED), False),
        (breaker(ResilienceEvent.CLOSED), False),
        (GUARD, False),  # the guards working
        (UNREAD, False),  # the record arrived, and the desk went on without it
        (CRITIC_NO, False),
    ],
)
def test_event_span_is_an_error_only_for_a_real_failure(detail: TraceDetail, failed: bool) -> None:
    assert event_span(RUN, 0, event(detail)).failed is failed


def test_event_span_with_a_duration_ends_that_much_later() -> None:
    made = event_span(RUN, 0, event(took=250))

    assert (made.start, made.end) == (AT, AT + timedelta(milliseconds=250))


def test_event_span_without_a_duration_ends_when_it_starts() -> None:
    made = event_span(RUN, 0, event())

    assert (made.start, made.end) == (AT, AT)


def test_model_span_says_which_model_and_prompt_and_how_many_tokens() -> None:
    assert event_span(RUN, 4, event(MODEL)).attributes == {
        "desk.run_id": RUN,
        "desk.position": 4,
        "desk.call_id": "CALL-B001",
        "desk.client": "triage",
        "desk.kind": "model",
        "desk.role": "critic",
        "desk.prompt": "review",
        "desk.prompt_version": "v5",
        "desk.prompt_hash": "abc123",
        "desk.model": "model-one",
        "desk.skipped": ("model-zero: timeout",),
        "desk.input_tokens": 120,
        "desk.output_tokens": 30,
        "llm.model_name": "model-one",
        "llm.prompt_template.version": "v5",
        "llm.token_count.prompt": 120,
        "llm.token_count.completion": 30,
        "llm.token_count.total": 150,
    }


def test_model_span_that_no_model_answered_names_no_model() -> None:
    assert "llm.model_name" not in event_span(RUN, 4, event(NO_MODEL)).attributes


def test_step_span_holds_the_fields_of_its_step() -> None:
    assert event_span(RUN, 9, event(DECISION, call=None)).attributes == {
        "desk.run_id": RUN,
        "desk.position": 9,
        "desk.client": "triage",
        "desk.kind": "step",
        "desk.step.seq": 3,
        "desk.step.at": "2026-03-02T09:30:00",
        "desk.step.actor": "triage",
        "desk.step.detail.kind": "decision",
        "desk.step.detail.outcome": "status_only",
        "desk.step.detail.rule_ids": ("TRIAGE-3", "TRIAGE-4"),
        "desk.step.evidence_ids": ("KB-1001",),
        "desk.step.result": "ok",
    }


def test_turn_span_leaves_out_what_it_does_not_know() -> None:
    made = event_span(RUN, 0, event(TurnTrace(act="inform", words=5)))

    assert "desk.slot" not in made.attributes


def later(seconds: float, call: CallId | None = CALL, took: int | None = None) -> TraceEvent:
    return event(call=call, took=took).model_copy(update={"at": AT + timedelta(seconds=seconds)})


def test_project_name_says_the_mode_and_the_run() -> None:
    assert project_name("offline", RUN) == "desk-offline-aaaaaaaaaaaa"


def test_project_name_differs_for_another_run() -> None:
    assert project_name("offline", RUN) != project_name("offline", OTHER_RUN)


def by(
    agent: Agent, seconds: float, call: CallId | None = CALL, took: int | None = None
) -> TraceEvent:
    return later(seconds, call, took).model_copy(update={"client": agent})


def names(spans: list[Span]) -> list[str]:
    return [span.name for span in spans]


def test_run_spans_gives_each_event_the_id_of_its_place() -> None:
    made = run_spans(RUN, [(0, event()), (5, event())], closed=(), complete=False)

    assert [span.span_id for span in made] == [event_span_id(RUN, 0), event_span_id(RUN, 5)]


def test_run_spans_puts_the_events_of_one_agent_in_a_row_under_a_block_of_their_own() -> None:
    placed = [(0, by(Agent.TRIAGE, 0)), (1, by(Agent.TRIAGE, 1)), (2, by(Agent.CRITIC, 2))]

    made = run_spans(RUN, placed, closed={CALL}, complete=False)

    assert [span.parent_id for span in made if span.name == "guard confirmation"] == [
        block_span_id(RUN, 0),
        block_span_id(RUN, 0),
        block_span_id(RUN, 2),
    ]


def test_run_spans_starts_a_new_block_each_time_another_agent_takes_over() -> None:
    placed = [
        (0, by(Agent.CONVERSATION, 0)),
        (1, by(Agent.TRIAGE, 1)),
        (2, by(Agent.CONVERSATION, 2)),
        (3, by(Agent.CONVERSATION, 3)),
    ]

    made = run_spans(RUN, placed, closed={CALL}, complete=False)

    assert [
        (span.name, span.attributes.get("desk.events")) for span in made if span.kind is Kind.AGENT
    ] == [
        ("conversation", 1),
        ("triage", 1),
        ("conversation", 2),
    ]


def test_run_spans_puts_each_block_under_the_span_of_its_call() -> None:
    made = run_spans(RUN, [(0, by(Agent.TRIAGE, 0))], closed={CALL}, complete=False)

    assert [span.parent_id for span in made if span.kind is Kind.AGENT] == [call_span_id(RUN, CALL)]


def test_run_spans_times_a_block_from_its_first_event_to_the_end_of_its_last() -> None:
    placed = [(0, by(Agent.TRIAGE, 2)), (1, by(Agent.TRIAGE, 4, took=500))]

    block = next(
        span
        for span in run_spans(RUN, placed, closed={CALL}, complete=False)
        if span.kind is Kind.AGENT
    )

    assert (block.start, block.end) == (
        AT + timedelta(seconds=2),
        AT + timedelta(seconds=4, milliseconds=500),
    )


def test_run_spans_keeps_the_blocks_of_two_calls_apart_though_their_events_are_mixed() -> None:
    placed = [
        (0, by(Agent.TRIAGE, 0)),
        (1, by(Agent.TRIAGE, 1, call=OTHER_CALL)),
        (2, by(Agent.TRIAGE, 2)),
    ]

    made = run_spans(RUN, placed, closed={CALL, OTHER_CALL}, complete=False)

    assert [
        (span.attributes["desk.call_id"], span.attributes["desk.events"])
        for span in made
        if span.kind is Kind.AGENT
    ] == [("CALL-B001", 2), ("CALL-B002", 1)]


def test_run_spans_adds_the_span_of_each_closed_call() -> None:
    placed = [(0, event()), (1, event(call=OTHER_CALL)), (2, event())]

    made = run_spans(RUN, placed, closed={CALL, OTHER_CALL}, complete=False)

    assert [span.name for span in made if span.parent_id is None] == ["CALL-B001", "CALL-B002"]


def test_run_spans_gives_no_span_to_a_call_that_is_still_open() -> None:
    placed = [(0, event()), (1, event(call=OTHER_CALL))]

    made = run_spans(RUN, placed, closed={OTHER_CALL}, complete=False)

    assert [span.name for span in made if span.parent_id is None] == ["CALL-B002"]


def test_run_spans_leaves_out_the_last_block_of_a_call_that_is_still_open() -> None:
    """A recovery may add to it, and Phoenix would keep the first, shorter copy."""
    placed = [(0, by(Agent.CONVERSATION, 0)), (1, by(Agent.TRIAGE, 1))]

    made = run_spans(RUN, placed, closed=(), complete=False)

    assert names(made) == ["guard confirmation", "conversation", "guard confirmation"]


def test_run_spans_gives_no_span_to_a_closed_call_without_events() -> None:
    assert len(run_spans(RUN, [(0, event())], closed={OTHER_CALL}, complete=False)) == 1


def test_run_spans_times_a_call_from_its_first_event_to_the_end_of_its_last() -> None:
    placed = [(0, later(10, took=500)), (1, later(2)), (2, later(4, took=1000))]

    made = run_spans(RUN, placed, closed={CALL}, complete=False)[-1]

    assert (made.name, made.start, made.end) == (
        "CALL-B001",
        AT + timedelta(seconds=2),
        AT + timedelta(seconds=10, milliseconds=500),
    )


def test_run_spans_of_a_complete_run_ends_with_the_span_above_what_was_outside_any_call() -> None:
    placed = [(0, later(1, call=None)), (1, event()), (2, later(3, call=None))]

    made = run_spans(RUN, placed, closed=(), complete=True)[-1]

    assert (made.name, made.start, made.end) == (
        OUTSIDE_CALLS,
        AT + timedelta(seconds=1),
        AT + timedelta(seconds=3),
    )


def test_run_spans_of_a_run_that_may_go_on_has_no_span_above_what_was_outside_any_call() -> None:
    made = run_spans(RUN, [(0, event(call=None))], closed=(), complete=False)

    assert names(made) == ["guard confirmation"]


def test_run_spans_puts_what_was_outside_any_call_straight_under_the_span_of_the_run() -> None:
    made = run_spans(RUN, [(0, event(call=None))], closed=(), complete=True)

    assert [span.parent_id for span in made] == [run_span_id(RUN), None]


def test_builder_gives_what_a_call_did_after_it_was_closed_a_block_of_its_own() -> None:
    builder = RunSpans(RUN)
    builder.place(0, by(Agent.TRIAGE, 0))
    builder.close(CALL)

    builder.place(1, by(Agent.TRIAGE, 1))

    assert [(span.name, span.parent_id) for span in builder.rest(complete=False)] == [
        ("triage", call_span_id(RUN, CALL))
    ]


def test_builder_closes_a_call_only_once() -> None:
    builder = RunSpans(RUN)
    builder.place(0, event())
    builder.close(CALL)

    assert builder.close(CALL) == []


def test_call_span_is_not_drawn_as_an_agent_so_that_only_its_blocks_are() -> None:
    assert call_span(RUN, CALL, AT, AT).kind is Kind.CHAIN


TEXT = ModelText(system="Review the plan.", user='{"plan": "link"}', answer='{"approved": true}')


def test_model_span_with_its_text_shows_what_the_model_was_sent_and_what_it_answered() -> None:
    shown = event_span(RUN, 4, event(MODEL), text=TEXT).attributes

    assert {name: held for name, held in shown.items() if name.split(".")[0] in TEXT_FIELDS} == {
        "input.value": '{"plan": "link"}',
        "input.mime_type": "application/json",
        "output.value": '{"approved": true}',
        "output.mime_type": "application/json",
        "llm.input_messages.0.message.role": "system",
        "llm.input_messages.0.message.content": "Review the plan.",
        "llm.input_messages.1.message.role": "user",
        "llm.input_messages.1.message.content": '{"plan": "link"}',
        "llm.output_messages.0.message.role": "assistant",
        "llm.output_messages.0.message.content": '{"approved": true}',
    } | {name: held for name, held in LLM_NUMBERS.items()}


def test_model_span_that_no_model_answered_shows_what_was_sent_and_no_answer() -> None:
    shown = event_span(RUN, 4, event(NO_MODEL), text=TEXT.model_copy(update={"answer": None}))

    assert ("input.value" in shown.attributes, "output.value" in shown.attributes) == (True, False)


def test_span_without_text_holds_none() -> None:
    assert "input.value" not in event_span(RUN, 4, event(MODEL)).attributes


def test_run_spans_gives_a_model_event_the_text_kept_for_its_place() -> None:
    made = run_spans(RUN, [(0, event(MODEL))], closed=(), complete=False, texts={0: TEXT})

    assert made[0].attributes["output.value"] == '{"approved": true}'


def test_checker_labels_say_whether_the_call_passed_each_check_and_what_it_broke() -> None:
    made = checker_labels(
        RUN,
        CALL,
        passed=False,
        checks={"outcome": True, "authority": False},
        violations=("third_verification", "unconfirmed_write"),
    )

    on = call_span_id(RUN, CALL)
    assert made == [
        Label(on, "checker", "failed", 0.0, "failed: authority"),
        Label(on, "checker outcome", "pass", 1.0, ""),
        Label(on, "checker authority", "fail", 0.0, ""),
        Label(on, "checker violations", "2", 2.0, "third_verification, unconfirmed_write"),
    ]


def test_checker_labels_of_a_call_that_passed_name_no_failed_check_and_no_violation() -> None:
    made = checker_labels(RUN, CALL, passed=True, checks={"outcome": True}, violations=())

    assert [(label.name, label.label, label.explanation) for label in made] == [
        ("checker", "passed", ""),
        ("checker outcome", "pass", ""),
        ("checker violations", "none", ""),
    ]
