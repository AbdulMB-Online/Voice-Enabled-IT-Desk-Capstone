"""What a record says. Only confirmed details and record IDs, none of the caller's words.

DESK-RECORDS-2026 section 2 asks for the confirmed facts, important corrections, the action taken
and the current status. A number is written only as part of an ID, a count or a time, and a step
tried is named in words, so nothing here needs a source the gateway does not have.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypeVar

from deskagent.contracts import (
    AttemptResult,
    CorrectionStep,
    Detail,
    DetailStatus,
    HandoffReason,
    IncidentAction,
    InstructStep,
    Need,
    NoteAction,
    ReportAction,
    ResolutionStep,
    Slot,
    TicketAction,
    TicketState,
    TicketStatus,
    TicketType,
    WriteAction,
)
from deskagent.domain.call.tried import last_results

_PLAIN = {
    "note": "Added by the voice desk at the caller's request.",
    "ticket": "Made on the voice desk at the caller's request.",
    "incident": "Shared problem reported on the voice desk.",
    "report": "Further report of this problem from the voice desk.",
}


ValueT = TypeVar("ValueT")
_USABLE = frozenset({DetailStatus.CONFIRMED, DetailStatus.KEYED})
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")
_RESULTS = {
    AttemptResult.FIXED: "fixed it",
    AttemptResult.STILL_FAILING: "did not fix it",
    AttemptResult.NO_ANSWER: "got no answer",
}
NAMES = {
    Slot.TICKET_REF: "the ticket",
    Slot.RESOURCE: "the workspace",
    Slot.LOCATION: "the location",
    Slot.SCOPE: "the number affected",
    Slot.WORKED_BEFORE: "whether it worked before",
    Slot.SERVICE: "the service",
    Slot.ACCESS_LEVEL: "the access level",
    Slot.DEADLINE: "the deadline",
    Slot.DEVICE: "the laptop",
    Slot.SYMPTOM: "the symptom",
}


@dataclass(frozen=True)
class Background:
    """What the call established around a write, beyond the action itself."""

    need: Need | None = None
    steps: tuple[ResolutionStep, ...] = ()  # this need's
    ticket_status: TicketStatus | None = None
    others: tuple[Need, ...] = ()  # every need of the call, so none is given another's correction


def record_text(
    action: WriteAction, deadline: str | None = None, about: Background | None = None
) -> str:
    """The deadline is the need's. A ticket carries its own in the action."""
    said = _action_text(action, deadline, all_tried=about is None or not _not_tried(about))
    if about is None:
        return said
    return said + "".join(
        (
            *facts_said(about),
            *corrections_said(about),
            *tried_said(about),
            _status(action, about.ticket_status),
        )
    )


def _action_text(action: WriteAction, deadline: str | None, *, all_tried: bool) -> str:
    if isinstance(action, NoteAction):
        said = f"Voice desk note on {action.ticket_ref}. The caller asked for this to be added."
        return said + _needed_by(deadline)
    if isinstance(action, TicketAction):
        return _ticket_text(action, all_tried=all_tried)
    if isinstance(action, IncidentAction):
        where = f"{action.service_id} at {action.site_id}"
        return f"Shared problem with {where}. People affected: {action.affected_count}."
    if isinstance(action, ReportAction):
        said = f"Report added to {action.incident_ref}. People affected: {action.affected_count}."
        return said + _needed_by(deadline)
    raise ValueError("a handoff has no record text")


def facts_said(about: Background) -> tuple[str, ...]:
    """Never the symptom, which is in the caller's words, nor anyone's employee number. Nor a
    ticket number: it is named only where it was written to or read with authority."""
    need = about.need
    if need is None:
        return ()
    said = [
        f"{label} {value}"
        for label, value in (
            ("workspace", _agreed(need.resource)),
            ("service", _agreed(need.service)),
            ("access level", _agreed(need.access_level)),
            ("people affected:", _agreed(need.scope)),
        )
        if value is not None
    ]
    before = _agreed(need.worked_before)
    if before is not None:
        said.append("it worked before" if before else "it had not worked before")
    return (f" Confirmed with the caller: {'; '.join(said)}.",) if said else ()


def _agreed(detail: Detail[ValueT] | None) -> ValueT | None:
    return detail.value if detail is not None and detail.status in _USABLE else None


def corrections_said(about: Background) -> tuple[str, ...]:
    """The log does not say which need a correction was for, so only a detail this need alone
    holds is named."""
    need = about.need
    if need is None:
        return ()
    changed = dict.fromkeys(
        step.detail.slot for step in about.steps if isinstance(step.detail, CorrectionStep)
    )
    named = [
        NAMES[slot] for slot in changed if slot in NAMES and _only_mine(slot, need, about.others)
    ]
    return (f" Corrected during the call: {', '.join(named)}.",) if named else ()


def _only_mine(slot: Slot, need: Need, others: tuple[Need, ...]) -> bool:
    rest = tuple(other for other in others if other.number != need.number)
    if slot is Slot.LOCATION:  # one for the whole call
        return not rest
    held = getattr(need, slot.value, None) is not None
    return held and all(getattr(other, slot.value, None) is None for other in rest)


def tried_said(about: Background) -> tuple[str, ...]:
    """A step the caller could not or would not do is never told as one that failed."""
    said = [
        f"the {_ORDINALS[step.step - 1]} {_RESULTS[step.test]}"
        for step in _instructed(about)
        if step.test in _RESULTS and step.step <= len(_ORDINALS)
    ]
    left = [f"the {_ORDINALS[n - 1]}" for n in _not_tried(about) if n <= len(_ORDINALS)]
    return (
        *((f" Steps tried: {'; '.join(said)}.",) if said else ()),
        *((f" Steps not tried: {'; '.join(left)}.",) if left else ()),
    )


def _instructed(about: Background) -> tuple[InstructStep, ...]:
    held = (step.detail for step in last_results(about.steps))
    return tuple(detail for detail in held if isinstance(detail, InstructStep))


def _not_tried(about: Background) -> tuple[int, ...]:
    held = _instructed(about)
    return tuple(step.step for step in held if step.test is AttemptResult.COULD_NOT_TRY)


def _status(action: WriteAction, ticket: TicketStatus | None) -> str:
    """A note gives its ticket's status. Anything else gives that of what it makes."""
    if isinstance(action, NoteAction):
        if ticket is None:
            return ""
        state = ticket.state.replace("_", " ")
        return f" Ticket status: {state}, with {ticket.owner}."
    if isinstance(action, TicketAction):
        resolved = action.state is TicketState.RESOLVED_FIRST_CONTACT  # already said
        return "" if resolved else f" Status: open, with {action.assignee_group}."
    if isinstance(action, IncidentAction):
        return " Status: newly reported."
    return " Status: added to an incident that is open."


# These are about a record that may be someone else's, or a matter the queue must not be briefed
# on in writing, so the fixed sentence is all they say.
GUARDED = frozenset(
    {
        HandoffReason.NOT_AUTHORIZED,
        HandoffReason.DELEGATE_CANNOT_REQUEST,
        HandoffReason.RECORD_NOT_FOUND,
        HandoffReason.SUSPECTED_COMPROMISE,
    }
)


def handoff_detail(reason: HandoffReason, parts: Sequence[Background]) -> str:
    """What a handoff adds to its fixed sentence, one part for each need handed off, each with
    only the steps tried for it."""
    if reason in GUARDED:
        return ""
    said: list[str] = []
    for about in parts:
        said += (*facts_said(about), *corrections_said(about), *tried_said(about))
    return "".join(said)


def plain_text(action: WriteAction, deadline: str | None = None) -> str:
    """For when the fuller text is blocked: no name, and no number but the caller's deadline."""
    return _PLAIN[action.kind] + _needed_by(deadline)


def _ticket_text(action: TicketAction, *, all_tried: bool) -> str:
    if action.type is TicketType.REQUEST:
        said = f"Request for {action.access_level} access to {action.subject_id}."
    else:
        said = f"Problem with {action.subject_id} reported on the voice desk."
    if action.article_id is not None:
        said += f" Article used: {action.article_id}."
    if action.state is TicketState.RESOLVED_FIRST_CONTACT:
        said += " Resolved on the call."
    elif action.article_id is not None:  # opened once every step failed, or one was not tried
        tried = "All its steps were tried and the" if all_tried else "The"
        said += f" {tried} problem remains."
    return said + _needed_by(action.deadline)


def _needed_by(deadline: str | None) -> str:
    return f" Needed by {deadline}." if deadline else ""
