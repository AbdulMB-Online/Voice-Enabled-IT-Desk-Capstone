"""DESK-ACCESS-2026 sections 3 and 4: what the entitlements say, never what the caller recalls."""

from datetime import date

import pytest

from deskagent.contracts import AccessLevel, EmployeeId, Entitlement, ResourceId
from deskagent.domain.removal import WhoDecided
from deskagent.domain.triage.access_history import (
    History,
    classify_history,
    holds_only_other_levels,
)

ANA = EmployeeId("EMP-1")
RES = ResourceId("RES-1")
MARKER = frozenset({"no owner decision recorded", "without a decision by the owner"})
OWNERS = frozenset(
    {"removed by the workspace owner", "removed by the owner", "ended by the workspace owner"}
)


def held(granted: str, removed: str | None = None, reason: str | None = None) -> Entitlement:
    return Entitlement(
        employee_id=ANA,
        resource_id=RES,
        level=AccessLevel.READ_ONLY,
        granted=date.fromisoformat(granted),
        removed=date.fromisoformat(removed) if removed else None,
        removed_reason=reason,
    )


JOBS = frozenset({"cleanup job"})
LOST = "Removed in error by a bulk cleanup; no owner decision recorded"
OWNER = "Removed by the workspace owner at project close"


def test_classify_history_without_entitlements_is_never_held() -> None:
    assert classify_history((), RES, MARKER, OWNERS).history is History.NEVER_HELD


def test_classify_history_ignores_other_resources() -> None:
    other = held("2026-01-01").model_copy(update={"resource_id": ResourceId("RES-2")})

    assert classify_history((other,), RES, MARKER, OWNERS).history is History.NEVER_HELD


def test_classify_history_still_in_place_is_held() -> None:
    assert classify_history((held("2026-01-01"),), RES, MARKER, OWNERS).history is History.HELD


def test_classify_history_removed_without_owner_decision_is_lost() -> None:
    entitlements = (held("2026-01-01", "2026-05-01", LOST),)

    assert classify_history(entitlements, RES, MARKER, OWNERS).history is History.LOST


def test_classify_history_removed_by_owner_is_owner_removed() -> None:
    entitlements = (held("2026-01-01", "2026-05-01", OWNER),)

    assert classify_history(entitlements, RES, MARKER, OWNERS).history is History.OWNER_REMOVED


def test_classify_history_latest_grant_decides_when_lost_after_owner_removed() -> None:
    entitlements = (held("2025-01-01", "2025-06-01", OWNER), held("2026-01-01", "2026-05-01", LOST))

    assert classify_history(entitlements, RES, MARKER, OWNERS).history is History.LOST


def test_classify_history_latest_grant_decides_when_owner_removed_after_loss() -> None:
    entitlements = (held("2026-01-27", "2026-06-26", OWNER), held("2025-09-16", "2026-02-03", LOST))

    assert classify_history(entitlements, RES, MARKER, OWNERS).history is History.OWNER_REMOVED


def test_classify_history_removal_with_no_reason_is_not_assumed_lost() -> None:
    entitlements = (held("2026-01-01", "2026-05-01", None),)

    assert classify_history(entitlements, RES, MARKER, OWNERS).history is History.UNCLEAR


def test_classify_history_reports_the_level_of_the_latest_grant() -> None:
    assert (
        classify_history((held("2026-01-01"),), RES, MARKER, OWNERS).level is AccessLevel.READ_ONLY
    )


@pytest.mark.parametrize("marker", ["", "  "])
def test_classify_history_blank_marker_is_refused(marker: str) -> None:
    with pytest.raises(ValueError, match="marker"):
        classify_history((), RES, frozenset({marker}), OWNERS)


def test_classify_history_removal_with_a_blank_reason_is_not_assumed_owner_removed() -> None:
    entitlements = (held("2026-01-01", "2026-05-01", "   "),)

    assert classify_history(entitlements, RES, MARKER, OWNERS).history is History.UNCLEAR


@pytest.mark.parametrize(
    "reason",
    [
        "Removed by the workspace owner at project close",
        "Removed by the owner after the engagement ended",
        "Access ended by the workspace owner",
        "REMOVED BY THE WORKSPACE OWNER DURING AN ACCESS REVIEW",
    ],
)
def test_classify_history_reason_naming_the_owner_is_owner_removed(reason: str) -> None:
    entitlements = (held("2026-01-01", "2026-05-01", reason),)

    assert classify_history(entitlements, RES, MARKER, OWNERS).history is History.OWNER_REMOVED


@pytest.mark.parametrize(
    "reason",
    [
        "Cleared by a script without the owner being asked",
        "Something nobody has seen before",
    ],
)
def test_classify_history_reason_that_matches_nothing_is_unclear(reason: str) -> None:
    entitlements = (held("2026-01-01", "2026-05-01", reason),)

    assert classify_history(entitlements, RES, MARKER, OWNERS).history is History.UNCLEAR


def test_classify_history_reason_saying_no_owner_decision_is_lost_even_if_it_names_the_owner() -> (
    None
):
    reason = "Removed by the owner's old group sync; no owner decision recorded"
    entitlements = (held("2026-01-01", "2026-05-01", reason),)

    assert classify_history(entitlements, RES, MARKER, OWNERS).history is History.LOST


def test_classify_history_blank_owner_markers_are_refused() -> None:
    with pytest.raises(ValueError, match="marker"):
        classify_history((), RES, MARKER, frozenset({" "}))


@pytest.mark.parametrize(
    "reason",
    [
        "Removed without a decision by the owner",
        "Access removed without a decision by the owner at the cutover",
    ],
)
def test_classify_history_the_policys_own_phrase_is_lost_not_owner_removed(reason: str) -> None:
    entitlements = (held("2026-01-01", "2026-05-01", reason),)

    assert classify_history(entitlements, RES, MARKER, OWNERS).history is History.LOST


def test_classify_history_no_lost_markers_is_refused() -> None:
    with pytest.raises(ValueError, match="marker"):
        classify_history((), RES, frozenset(), OWNERS)


CONTRIBUTOR = AccessLevel.CONTRIBUTOR


def test_holds_only_other_levels_with_another_level_in_place_is_true() -> None:
    assert holds_only_other_levels((held("2026-01-01"),), RES, CONTRIBUTOR)


def test_holds_only_other_levels_when_the_level_is_in_place_is_false() -> None:
    assert not holds_only_other_levels((held("2026-01-01"),), RES, AccessLevel.READ_ONLY)


def test_holds_only_other_levels_with_no_grant_is_false() -> None:
    assert not holds_only_other_levels((), RES, CONTRIBUTOR)


def test_holds_only_other_levels_ignores_other_resources() -> None:
    other = held("2026-01-01").model_copy(update={"resource_id": ResourceId("RES-2")})

    assert not holds_only_other_levels((other,), RES, CONTRIBUTOR)


@pytest.mark.parametrize("reason", [LOST, OWNER, None], ids=["lost", "owner", "no-reason"])
def test_holds_only_other_levels_after_any_removal_is_false(reason: str | None) -> None:
    """Something was taken away, so it may be a loss: the history's own rules decide that."""
    entitlements = (held("2025-01-01", "2025-06-01", reason), held("2026-01-01"))

    assert not holds_only_other_levels(entitlements, RES, CONTRIBUTOR)


@pytest.mark.parametrize(
    ("reason", "history"),
    [
        ("Removed by a nightly cleanup job", History.LOST),
        ("Removed by the workspace owner via a cleanup job", History.OWNER_REMOVED),
        ("Cleanup job; removed without a decision by the owner", History.LOST),
        ("Removed by the owner in a cleanup job; no owner decision recorded", History.LOST),
    ],
    ids=["job alone", "owner and job", "job and no decision", "all three"],
)
def test_classify_history_job_says_how_and_not_who(reason: str, history: History) -> None:
    removed = held("2026-01-01", "2026-05-01", reason)

    assert classify_history((removed,), RES, MARKER, OWNERS, JOBS).history is history


def test_classify_history_job_with_no_job_markers_is_unclear() -> None:
    removed = held("2026-01-01", "2026-05-01", "Removed by a nightly cleanup job")

    assert classify_history((removed,), RES, MARKER, OWNERS).history is History.UNCLEAR


UNKNOWN = "Dropped while old groups were tidied away"


def test_classify_history_gives_the_reason_that_no_marker_matched() -> None:
    removed = held("2026-01-01", "2026-02-01", UNKNOWN)

    found = classify_history((removed,), RES, MARKER, OWNERS, JOBS)

    assert (found.history, found.unread) == (History.UNCLEAR, UNKNOWN)


@pytest.mark.parametrize("reason", [None, "  ", "Removed by a nightly cleanup job"])
def test_classify_history_with_nothing_left_to_read_gives_no_reason(reason: str | None) -> None:
    removed = held("2026-01-01", "2026-02-01", reason)

    assert classify_history((removed,), RES, MARKER, OWNERS, JOBS).unread is None


@pytest.mark.parametrize(
    ("who", "history"),
    [
        (WhoDecided.OWNER, History.OWNER_REMOVED),
        (WhoDecided.NOT_OWNER, History.LOST),
        (WhoDecided.UNCLEAR, History.UNCLEAR),
    ],
)
def test_classify_history_takes_a_reading_for_a_reason_no_marker_matched(
    who: WhoDecided, history: History
) -> None:
    removed = held("2026-01-01", "2026-02-01", UNKNOWN)

    assert classify_history((removed,), RES, MARKER, OWNERS, JOBS, who).history is history


@pytest.mark.parametrize(
    ("reason", "history"),
    [("Removed by a nightly cleanup job", History.LOST), (None, History.UNCLEAR)],
)
def test_classify_history_a_reading_never_outweighs_the_markers_or_a_missing_reason(
    reason: str | None, history: History
) -> None:
    removed = held("2026-01-01", "2026-02-01", reason)

    found = classify_history((removed,), RES, MARKER, OWNERS, JOBS, WhoDecided.OWNER)

    assert found.history is history
