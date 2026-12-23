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
    entitlements: Iterable[Entitlement], resource_id: ResourceId, no_decision_marker: str
) -> AccessHistory:
    """The latest grant for the resource decides. The marker is the service's own wording."""
    marker = no_decision_marker.strip().lower()
    if not marker:
        raise ValueError("the no-decision marker must not be blank")
    grants = sorted(
        (found for found in entitlements if found.resource_id == resource_id),
        key=lambda found: found.granted,
    )
    if not grants:
        return AccessHistory(History.NEVER_HELD, None)
    latest = grants[-1]
    return AccessHistory(_history_of(latest, marker), latest.level)


def _history_of(latest: Entitlement, marker: str) -> History:
    if latest.removed is None:
        return History.HELD
    reason = (latest.removed_reason or "").strip().lower()
    if not reason:
        return History.UNCLEAR  # no reason is no proof that the owner decided
    if marker in reason:
        return History.LOST
    return History.OWNER_REMOVED
