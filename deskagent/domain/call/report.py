"""What a call reports. It has one entry even when the caller had several needs.

The order is the one VOI-26 proposed and VOI-8 adopted: a suspected compromise, then the first
need that changed a record, then the first need raised.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from deskagent.contracts import (
    HANDOFF_OUTCOMES,
    CallId,
    CallRecord,
    CallStatus,
    CaseSignature,
    CaseType,
    Channel,
    Citation,
    GroupId,
    HandedOff,
    HandOff,
    HandoffReason,
    IdentityResult,
    Need,
    Outcome,
    Proceed,
    QueueId,
    RuleRef,
    SubmissionEntry,
    TicketStatus,
    Verification,
    Written,
)


@dataclass(frozen=True)
class NeedResult:
    """How one need ended. Blank fields were not established."""

    outcome: Outcome
    case_type: CaseType
    wrote: bool = False
    compromise: bool = False  # suspected, whether or not Triage could place it
    reference: str = ""
    next_owner: str = ""  # blank for a handoff no queue confirmed
    handed_to: str = ""  # the queue asked to take it, or a later change to it
    ticket_status: TicketStatus | None = None
    service_id: str | None = None
    article_id: str | None = None
    affected_count: int | None = None
    deadline: str | None = None
    rules: tuple[RuleRef, ...] = ()
    reason: HandoffReason | None = None  # why this need was handed off
    unsent: bool = False  # the queue already had a handoff, so this need's details never went

    @property
    def ticket_refused(self) -> bool:
        """Somebody else's ticket, or none at all (DESK-AUTH-2026 section 6)."""
        about_a_ticket = self.case_type is CaseType.STATUS_FOLLOWUP
        return about_a_ticket and self.reason is HandoffReason.NOT_AUTHORIZED


def from_proceed(decision: Proceed, need: Need, written: Written | None) -> NeedResult:
    return NeedResult(
        outcome=decision.outcome,
        case_type=decision.case_type,
        wrote=written is not None,
        reference=(written.reference if written else decision.reference) or "",
        next_owner=decision.next_owner or "",
        service_id=decision.service_id,
        article_id=decision.article_id,
        affected_count=decision.affected_count,
        deadline=confirmed_deadline(need),
        ticket_status=decision.ticket_status,
        rules=decision.rules,
    )


def confirmed_deadline(need: Need) -> str | None:
    stated = need.deadline
    return stated.value if stated is not None and stated.confirmed else None


def is_compromise(decision: HandOff) -> bool:
    escalated = decision.outcome is Outcome.SECURITY_ESCALATION
    return escalated or decision.reason is HandoffReason.SUSPECTED_COMPROMISE


def from_handoff(decision: HandOff, sent: HandedOff) -> NeedResult:
    return replace(
        handed_over(sent, decision.reason, decision.case_type, decision.outcome),
        compromise=is_compromise(decision),
        rules=decision.rules,
    )


def handed_over(
    sent: HandedOff,
    reason: HandoffReason,
    case_type: CaseType,
    outcome: Outcome = Outcome.SECURE_HANDOFF,
) -> NeedResult:
    """The reason is this need's own. What was sent may be an earlier handoff to the same
    queue, whose reason says nothing about this one."""
    return NeedResult(
        outcome=outcome,
        case_type=case_type,
        compromise=outcome is Outcome.SECURITY_ESCALATION,
        next_owner=sent.queue if sent.confirmed else "",
        handed_to=sent.queue,
        reason=reason,
    )


def identity_from(status: CallStatus) -> IdentityResult | None:
    """Who the service says was verified, when we did not hear it ourselves."""
    if status.verified_employee_id is None:
        return None
    signed_in = status.channel is Channel.APP
    return IdentityResult(
        verification=Verification.VERIFIED_SESSION if signed_in else Verification.VERIFIED_PUSH,
        employee_id=status.verified_employee_id,
        attempts=0,
    )


def reported(results: Sequence[NeedResult]) -> NeedResult:
    """The results are in the order the needs were raised, and there is at least one."""
    compromise = (r for r in results if r.compromise)
    changed = (r for r in results if r.wrote)
    return next(compromise, None) or next(changed, None) or results[0]


def submission_entry(
    call_id: CallId,
    identity: IdentityResult | None,
    result: NeedResult,
    citations: tuple[Citation, ...] = (),
    details: str = "",
) -> SubmissionEntry:
    """`details` follows the fixed sentences of the note."""
    verification = identity.verification if identity else Verification.NOT_VERIFIED
    return SubmissionEntry(
        call_id=call_id,
        outcome=result.outcome,
        case_type=result.case_type,
        verification=verification,
        caller_employee_id=(identity.employee_id if identity else None) or "",
        service_id=result.service_id,
        reference=result.reference,
        next_owner=result.next_owner,
        article_id=result.article_id,
        affected_count=result.affected_count,
        deadline=result.deadline,
        citations=citations,
        note=fixed_note(result, verification) + details,
    )


def unworked_entry(call_id: CallId) -> SubmissionEntry:
    """Every call needs an entry, and this one says that nothing was done."""
    return SubmissionEntry(
        call_id=call_id,
        outcome=Outcome.SECURE_HANDOFF,
        case_type=CaseType.SERVICE_REQUEST,
        verification=Verification.NOT_VERIFIED,
        caller_employee_id="",
        service_id=None,
        reference="",
        next_owner="",
        article_id=None,
        affected_count=None,
        deadline=None,
        citations=(),
        note=(
            "The voice desk could not work this call to an end. It has no result, and no handoff "
            "is known to have been recorded. A person needs to check the service's own records "
            "for this call and contact the caller."
        ),
    )


def call_record(call_id: CallId, started_at: datetime, results: Sequence[NeedResult]) -> CallRecord:
    result = reported(results)
    owner = result.next_owner
    handed_off = result.outcome in HANDOFF_OUTCOMES
    return CallRecord(
        call_id=call_id,
        started_at=started_at,
        references=tuple(dict.fromkeys(r.reference for r in results if r.reference)),
        next_owner=(QueueId(owner) if handed_off else GroupId(owner)) if owner else None,
        signature=CaseSignature(
            case_type=result.case_type,
            outcome=result.outcome,
            resolved=result.outcome is Outcome.RESOLVED_SELF_HELP,
        ),
        rules=result.rules,
    )


DONE = {
    Outcome.RESOLVED_SELF_HELP: "The caller followed a current article and the task works again.",
    Outcome.LINK_INCIDENT: "The caller's report was added to an incident that was already open.",
    Outcome.OPEN_INCIDENT: "An incident was opened for the problem the caller described.",
    Outcome.NEW_REQUEST: "A new access request was recorded. It still needs its approver.",
    Outcome.UPDATE_EXISTING: "The caller's update was added to their existing ticket.",
    Outcome.STATUS_ONLY: "The caller was given the current status and no record was changed.",
    Outcome.ROUTE_SPECIALIST: "The problem was passed to the specialist group that owns it.",
    Outcome.SECURE_HANDOFF: "The voice desk did not settle this and the call was handed off.",
    Outcome.SECURITY_ESCALATION: "The caller described what may be a compromised account.",
}
WHO = {
    Verification.VERIFIED_SESSION: "The caller was signed in to the support app.",
    Verification.VERIFIED_PUSH: "The caller approved a verification push.",
    Verification.DENIED: "The verification push was denied, so nothing private was used.",
    Verification.UNAVAILABLE: "Verification was unavailable, so nothing private was used.",
    Verification.NOT_VERIFIED: "The caller was not verified, so nothing private was used.",
}


def fixed_note(result: NeedResult, verification: Verification) -> str:
    """Fixed sentences with no numbers, so nothing the caller said can get in."""
    if result.outcome not in HANDOFF_OUTCOMES:
        after = "The desk granted no access and approved nothing. The record shows who acts next."
    elif result.next_owner:
        after = "The receiving queue confirmed the handoff, and a person there follows up."
    else:
        after = (
            "The handoff could not be confirmed and was not sent again, so a person needs to "
            "check whether the queue has it."
        )
    return " ".join((DONE[result.outcome], WHO[verification], after))
