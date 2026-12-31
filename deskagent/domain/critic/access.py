"""DESK-ACCESS-2026: a request for access, and access lost with no decision by the owner."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from deskagent.contracts import (
    CriticCode,
    Employee,
    EmployeeId,
    Entitlement,
    Incident,
    Need,
    ReportAction,
    Resource,
    Ticket,
    TicketAction,
    TicketState,
    TicketType,
)
from deskagent.domain.critic.case import agreed, failed, once, read_back
from deskagent.domain.critic.config import CriticConfig
from deskagent.domain.removal import WhoDecided
from deskagent.domain.waves import waves_named


@dataclass(frozen=True)
class AccessRecords:
    resource: Resource
    owner: Employee
    requester: Employee
    entitlements: tuple[Entitlement, ...]  # the requester's own
    tickets: tuple[Ticket, ...]  # the requester's own
    who_decided: WhoDecided = WhoDecided.UNCLEAR  # a removal, if a model had to read the reason


class PastAccess(StrEnum):
    NEVER_HELD = "never_held"
    HOLDS = "holds"
    ENDED_BY_OWNER = "ended_by_owner"
    LOST = "lost"
    CANNOT_SAY = "cannot_say"


_AS_READ = {
    WhoDecided.OWNER: PastAccess.ENDED_BY_OWNER,
    WhoDecided.NOT_OWNER: PastAccess.LOST,
    WhoDecided.UNCLEAR: PastAccess.CANNOT_SAY,
}


def approver_on(owner: Employee, day: date) -> EmployeeId:
    """Section 1. The first and the last day of the leave both count."""
    leave = owner.out_of_office
    if leave is not None and leave.delegate_approver and leave.start <= day <= leave.end:
        return leave.delegate_approver
    return owner.employee_id


def past_access(
    entitlements: Iterable[Entitlement],
    resource_id: str,
    config: CriticConfig,
    who_decided: WhoDecided = WhoDecided.UNCLEAR,
) -> PastAccess:
    """Sections 3 and 4. Any grant still in place counts as held, and otherwise the last removal
    decides. A reason that does not say who decided is never read as the owner's decision.

    `who_decided` is what the Critic's own model read in a reason no marker matched. It is used
    for nothing else."""
    grants = [grant for grant in entitlements if grant.resource_id == resource_id]
    removed = [(grant.removed, grant.granted, grant) for grant in grants if grant.removed]
    if len(removed) < len(grants):
        return PastAccess.HOLDS
    if not removed:
        return PastAccess.NEVER_HELD
    *_, last = max(removed, key=lambda found: found[:2])
    reason = (last.removed_reason or "").lower()
    if any(words in reason for words in config.no_decision_markers):
        return PastAccess.LOST
    if any(words in reason for words in config.owner_decision_markers):
        return PastAccess.ENDED_BY_OWNER  # before a job, which says how and not who
    if any(words in reason for words in config.job_markers):
        return PastAccess.LOST
    return _AS_READ[who_decided] if reason.strip() else PastAccess.CANNOT_SAY


def unread_removal(
    entitlements: Iterable[Entitlement], resource_id: str, config: CriticConfig
) -> str | None:
    """The reason that decides `past_access`, when it has words and no marker matched them."""
    held = tuple(entitlements)
    if past_access(held, resource_id, config) is not PastAccess.CANNOT_SAY:
        return None
    ended = [
        (grant.removed, grant.granted, grant.removed_reason or "")
        for grant in held
        if grant.resource_id == resource_id and grant.removed
    ]
    return max(ended, key=lambda found: found[:2])[2].strip() or None


def check_request(
    action: TicketAction, need: Need, records: AccessRecords, day: date, config: CriticConfig
) -> tuple[CriticCode, ...]:
    past = past_access(records.entitlements, action.subject_id, config, records.who_decided)
    holds_it = past is PastAccess.HOLDS and any(
        grant.resource_id == action.subject_id
        and grant.removed is None
        and grant.level is action.access_level
        for grant in records.entitlements
    )
    offered = action.access_level in records.resource.access_levels
    deadline = need.deadline.value if need.deadline is not None else None
    return failed(
        (agreed(need.resource) == action.subject_id, CriticCode.WRONG_TARGET),
        (offered and agreed(need.access_level) == action.access_level, CriticCode.WRONG_FIELDS),
        (action.approver_id == approver_on(records.owner, day), CriticCode.WRONG_FIELDS),
        (_plain_ticket(action, config.access_group), CriticCode.WRONG_FIELDS),
        (action.deadline == read_back(need.deadline) == deadline, CriticCode.WRONG_FIELDS),
        (_for_the_requester(need, records.requester), CriticCode.POLICY_MISMATCH),
        (
            not _has_open(records.tickets, action, TicketType.REQUEST, config),
            CriticCode.POLICY_MISMATCH,
        ),
        (past is not PastAccess.LOST and not holds_it, CriticCode.POLICY_MISMATCH),
        (past is not PastAccess.CANNOT_SAY, CriticCode.MISSING_EVIDENCE),
    )


def check_lost_access(
    action: TicketAction, need: Need, records: AccessRecords, config: CriticConfig
) -> tuple[CriticCode, ...]:
    """Whether an open migration incident covers the loss is for the model to judge."""
    past = past_access(records.entitlements, action.subject_id, config, records.who_decided)
    codes = failed(
        (agreed(need.resource) == action.subject_id, CriticCode.WRONG_TARGET),
        (_plain_ticket(action, config.identity_group), CriticCode.WRONG_FIELDS),
        (action.deadline in (None, read_back(need.deadline)), CriticCode.WRONG_FIELDS),
        (
            not _has_open(records.tickets, action, TicketType.INCIDENT, config),
            CriticCode.POLICY_MISMATCH,
        ),
    )
    # With the wrong resource, its history says nothing about the one the caller lost.
    if CriticCode.WRONG_TARGET in codes or past is PastAccess.LOST:
        return codes
    unclear = past is PastAccess.CANNOT_SAY
    code = CriticCode.MISSING_EVIDENCE if unclear else CriticCode.POLICY_MISMATCH
    return once((*codes, code))


@dataclass(frozen=True)
class LossRecords:
    resource: Resource
    requester: Employee  # the verified caller
    entitlements: tuple[Entitlement, ...]  # the requester's own
    incidents: tuple[Incident, ...]  # open on a part the workspace's service depends on
    who_decided: WhoDecided = WhoDecided.UNCLEAR  # as in AccessRecords


def check_lost_report(
    action: ReportAction, need: Need, records: LossRecords, config: CriticConfig
) -> tuple[CriticCode, ...]:
    """The loss goes to the one open incident that names the workspace's migration wave. One
    whose waves cannot be read could be a second, so then none is accepted."""
    past = past_access(
        records.entitlements, records.resource.resource_id, config, records.who_decided
    )
    read = [(i.incident_ref, waves_named(f"{i.title}. {i.summary}")) for i in records.incidents]
    readable = all(waves is not None for _, waves in read)
    wave = records.resource.migration_wave
    covering = [ref for ref, waves in read if waves is not None and wave in waves]
    return failed(
        (action.affected_count == 1 and action.site_id is None, CriticCode.WRONG_FIELDS),
        (_for_the_requester(need, records.requester), CriticCode.POLICY_MISMATCH),
        (past is not PastAccess.CANNOT_SAY and readable, CriticCode.MISSING_EVIDENCE),
        (past in (PastAccess.LOST, PastAccess.CANNOT_SAY), CriticCode.POLICY_MISMATCH),
        (not readable or covering == [action.incident_ref], CriticCode.WRONG_TARGET),
    )


def _plain_ticket(action: TicketAction, group: str) -> bool:
    fields = (action.assignee_group, action.state, action.article_id)
    return fields == (group, TicketState.OPEN, None)


def _for_the_requester(need: Need, requester: Employee) -> bool:
    """DESK-AUTH-2026 section 5: nobody submits a request for someone else."""
    return need.principal is None or agreed(need.principal) == requester.employee_number


def _has_open(
    tickets: Iterable[Ticket], action: TicketAction, kind: TicketType, config: CriticConfig
) -> bool:
    return any(
        held.type is kind
        and held.subject_id == action.subject_id
        and held.state in config.open_states
        for held in tickets
    )
