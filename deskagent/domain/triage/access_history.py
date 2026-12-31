"""DESK-ACCESS-2026 sections 3 and 4: what the entitlements say about one resource."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from deskagent.contracts import AccessLevel, Entitlement, ResourceId


class History(StrEnum):
    NEVER_HELD = "never_held"
    HELD = "held"  # in place today
    OWNER_REMOVED = "owner_removed"  # the owner decided, so the caller needs a new request
    LOST = "lost"  # removed with no owner decision: an incident
    UNCLEAR = "unclear"  # removed, with no reason that tells us who decided


@dataclass(frozen=True)
class AccessHistory:
    history: History
    level: AccessLevel | None  # the level of the latest grant, if there was one


def classify_history(
    entitlements: Iterable[Entitlement],
    resource_id: ResourceId,
    no_decision_markers: frozenset[str],
    owner_decision_markers: frozenset[str],
    job_markers: frozenset[str] = frozenset(),
) -> AccessHistory:
    """The latest grant for the resource decides. The markers are the service's own wording.

    Both sides are matched on purpose: a reason that says neither is unclear, never assumed
    to be the owner's decision. A job says how access was removed, not who decided.
    """
    lost = frozenset(marker.strip().lower() for marker in no_decision_markers)
    owner = frozenset(marker.strip().lower() for marker in owner_decision_markers)
    jobs = frozenset(marker.strip().lower() for marker in job_markers)
    if not lost or not owner or "" in lost | owner | jobs:
        raise ValueError("the decision markers must not be blank")
    grants = sorted(
        (found for found in entitlements if found.resource_id == resource_id),
        key=lambda found: found.granted,
    )
    if not grants:
        return AccessHistory(History.NEVER_HELD, None)
    latest = grants[-1]
    return AccessHistory(_history_of(latest, lost, owner, jobs), latest.level)


def holds_only_other_levels(
    entitlements: Iterable[Entitlement], resource_id: ResourceId, level: AccessLevel
) -> bool:
    """The caller has the resource today, nothing was ever taken away, and this level is not
    part of it. So it cannot have been lost: asking for it is asking for new access."""
    grants = [found for found in entitlements if found.resource_id == resource_id]
    untouched = all(found.removed is None for found in grants)
    return bool(grants) and untouched and all(found.level is not level for found in grants)


def _history_of(
    latest: Entitlement, lost: frozenset[str], owner: frozenset[str], jobs: frozenset[str]
) -> History:
    if latest.removed is None:
        return History.HELD
    reason = (latest.removed_reason or "").strip().lower()
    if not reason:
        return History.UNCLEAR  # no reason is no proof that the owner decided
    if any(marker in reason for marker in lost):  # checked first: "without a decision by the owner"
        return History.LOST
    if any(marker in reason for marker in owner):  # before a job: "by the owner via a cleanup job"
        return History.OWNER_REMOVED
    if any(marker in reason for marker in jobs):
        return History.LOST
    return History.UNCLEAR
