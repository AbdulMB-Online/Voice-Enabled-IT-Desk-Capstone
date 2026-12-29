"""The call summary built by code, and the numbered lines a model may write one from.

Both are made from confirmed details and the step log. Neither holds the caller's words, an
employee number, or a record read from the service.
"""

from collections.abc import Callable, Sequence

from deskagent.contracts import (
    HANDOFF_OUTCOMES,
    CallFacts,
    CorrectionStep,
    DecisionStep,
    HandoffStep,
    IncidentMatchStep,
    InstructStep,
    Need,
    ReadBackStep,
    ResolutionStep,
    Slot,
    StepResult,
    VerifyStep,
    WriteStep,
)
from deskagent.contracts.base import Contract, Count
from deskagent.domain.call.report import DONE, WHO, NeedResult, reported
from deskagent.domain.call.tried import last_results
from deskagent.domain.ticket.text import (
    GUARDED,
    NAMES,
    Background,
    corrections_said,
    facts_said,
    tried_said,
)

# The need's field for each detail a line may name. An employee's number and the caller's own
# words for a symptom are never among them.
_NAMED = (
    Slot.TICKET_REF,
    Slot.RESOURCE,
    Slot.SERVICE,
    Slot.ACCESS_LEVEL,
    Slot.SCOPE,
    Slot.DEADLINE,
)


class LogLine(Contract):
    number: Count  # the step's own number
    text: str


def template_details(
    results: Sequence[tuple[int | None, NeedResult]],
    facts: CallFacts | None,
    steps_for: Callable[[int | None], tuple[ResolutionStep, ...]],
    *,
    drafted: bool = False,
) -> str:
    """What follows the fixed sentences, the reported need first and every other one labelled.

    With `drafted`, only what no draft may replace: how each need ended, its reference and next
    owner.
    """
    needs = facts.needs if facts is not None else ()
    main = reported([result for _, result in results])
    ordered = sorted(results, key=lambda pair: pair[1] is not main)
    said: list[str] = []
    for position, (number, result) in enumerate(ordered):
        if position:
            said.append(f" Also raised: {DONE[result.outcome]}")
        need = next((n for n in needs if n.number == number), None)
        shown = need is not None and result.reason not in GUARDED
        if shown and not drafted:
            about = Background(need=need, steps=steps_for(number), others=needs)
            said += (*facts_said(about), *corrections_said(about), *tried_said(about))
        if result.reference:
            said.append(f" Reference: {result.reference}.")
        if result.next_owner:
            said.append(f" Next owner: {result.next_owner}.")
        elif position and result.handed_to:
            said.append(" That handoff could not be confirmed, so a person needs to check it.")
        if result.unsent:
            said.append(" These details are only here: the queue already had a handoff.")
    return "".join(said)


def named_tickets(results: Sequence[tuple[int | None, NeedResult]]) -> frozenset[str]:
    """The tickets this call wrote to, or read for a caller who may hear of them."""
    settled = [r for _, r in results if r.outcome not in HANDOFF_OUTCOMES]
    heard = (r.ticket_status.ticket_ref for r in settled if r.ticket_status is not None)
    return frozenset((*(r.reference for r in settled if r.reference), *heard))


def log_lines(
    facts: CallFacts | None, steps: Sequence[ResolutionStep], *, tickets: frozenset[str]
) -> tuple[LogLine, ...]:
    """A ticket number is given only if it is one of `tickets`. `steps` are those of a call with
    one need, so a result that was taken back can be left out."""
    needs = facts.needs if facts is not None else ()
    said = ((step.seq, _line(step, needs, tickets)) for step in last_results(steps))
    return tuple(LogLine(number=number, text=text) for number, text in said if text)


def _line(step: ResolutionStep, needs: tuple[Need, ...], tickets: frozenset[str]) -> str:
    """Empty for a step a summary has no use for, such as a lookup."""
    detail = step.detail
    if isinstance(detail, VerifyStep):
        return WHO[detail.verification]
    if isinstance(detail, ReadBackStep):
        return _confirmed(detail.slot, needs, tickets)
    if isinstance(detail, CorrectionStep):
        return f"The caller corrected {NAMES[detail.slot]}." if detail.slot in NAMES else ""
    if isinstance(detail, InstructStep):
        said = "".join(tried_said(Background(steps=(step,))))
        return said.replace(" Steps tried", "Article step").replace(
            " Steps not", "Article step not"
        )
    if isinstance(detail, IncidentMatchStep):
        matched = detail.component and detail.site and detail.symptom and detail.open_at_call
        return f"The problem matched incident {detail.incident_ref}." if matched else ""
    if isinstance(detail, DecisionStep):
        return f"Decided: {DONE[detail.outcome]}"
    if isinstance(detail, WriteStep):
        of = f": {detail.reference}" if detail.reference else ""
        return f"Recorded a {detail.write.value}{of}."
    if isinstance(detail, HandoffStep):
        unsure = "" if step.result is StepResult.OK else " This was not confirmed."
        return f"Handed off to {detail.queue}.{unsure}"
    return ""


def _confirmed(slot: Slot, needs: tuple[Need, ...], tickets: frozenset[str]) -> str:
    """The log does not say which need a read-back was for, so every value held is given."""
    if slot not in _NAMED:
        return ""
    held = (getattr(need, slot.value) for need in needs)
    values = dict.fromkeys(str(detail.value) for detail in held if detail and detail.confirmed)
    if slot is Slot.TICKET_REF:
        values = dict.fromkeys(value for value in values if value in tickets)
    return f"Confirmed {NAMES[slot]}: {', '.join(values)}." if values else ""
