"""DESK-ACCESS-2026, checked again from the records and not with Triage's functions."""

from datetime import date
from typing import Any

import pytest
from support.call_agents import detail
from support.critic import ACCESS_NEED, CONFIG, LOST, REQUEST, grant, need_in, review, ticket
from support.triage import employee

from deskagent.contracts import CriticCode, Employee, EmployeeId, Resource, TicketAction
from deskagent.domain.critic.access import (
    AccessRecords,
    PastAccess,
    approver_on,
    check_lost_access,
    check_request,
    past_access,
    unread_removal,
)
from deskagent.domain.removal import WhoDecided

DAY = date(2026, 9, 3)
LOST_REASON = "Removed by the migration, no owner decision recorded"
OWNER_REASON = "Ended by the workspace owner at project close"
AWAY = {"from": "2026-09-01", "to": "2026-09-08", "delegate_approver": "EMP-1002"}
GONE = grant("2026-08-20", LOST_REASON)


def person(ref: str, number: str, **changes: Any) -> Employee:
    return employee(EmployeeId(ref), **changes).model_copy(update={"employee_number": number})


def records(**changes: Any) -> AccessRecords:
    held: dict[str, Any] = {
        "resource": Resource.model_validate(
            {
                "resource_id": "RES-1",
                "name": "Larch Field",
                "service_id": "SVC-1",
                "owner_id": "EMP-1003",
                "access_levels": ["read-only", "contributor"],
                "migration_wave": 2,
            }
        ),
        "owner": person("EMP-1003", "E10003", leave=AWAY),
        "requester": person("EMP-1001", "E10001"),
        "entitlements": (),
        "tickets": (),
    }
    return AccessRecords(**{**held, **changes})


def request_codes(
    action: dict[str, Any] | None = None, need: dict[str, Any] | None = None, **held: Any
) -> tuple[CriticCode, ...]:
    asked = review({**REQUEST, **(action or {})}, {**ACCESS_NEED, **(need or {})})
    write = asked.proposal.action
    assert isinstance(write, TicketAction)
    return check_request(write, need_in(asked), records(**held), DAY, CONFIG)


def lost_codes(
    action: dict[str, Any] | None = None, need: dict[str, Any] | None = None, **held: Any
) -> tuple[CriticCode, ...]:
    asked = review({**LOST, **(action or {})}, {**ACCESS_NEED, **(need or {})})
    write = asked.proposal.action
    assert isinstance(write, TicketAction)
    return check_lost_access(
        write, need_in(asked), records(**{"entitlements": (GONE,), **held}), CONFIG
    )


def test_request_that_follows_the_policy_passes() -> None:
    assert request_codes() == ()


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 8, 31), "EMP-1003"),
        (date(2026, 9, 1), "EMP-1002"),
        (date(2026, 9, 8), "EMP-1002"),
        (date(2026, 9, 9), "EMP-1003"),
    ],
)
def test_approver_on_a_day(day: date, expected: str) -> None:
    assert approver_on(person("EMP-1003", "E10003", leave=AWAY), day) == expected


@pytest.mark.parametrize("leave", [None, {"from": "2026-09-01", "to": "2026-09-08"}])
def test_approver_with_nobody_named_is_the_owner(leave: dict[str, object] | None) -> None:
    assert approver_on(person("EMP-1003", "E10003", leave=leave), DAY) == "EMP-1003"


@pytest.mark.parametrize(
    ("grants", "expected"),
    [
        ((), PastAccess.NEVER_HELD),
        ((grant(resource_id="RES-2"),), PastAccess.NEVER_HELD),
        ((grant(),), PastAccess.HOLDS),
        ((GONE,), PastAccess.LOST),
        ((grant("2026-08-20", OWNER_REASON),), PastAccess.ENDED_BY_OWNER),
        ((grant("2026-08-20", "Cleared by a script"),), PastAccess.CANNOT_SAY),
        ((grant("2026-08-20", "Removed by a nightly cleanup job"),), PastAccess.LOST),
        (
            (grant("2026-08-20", "Removed by the workspace owner via a cleanup job"),),
            PastAccess.ENDED_BY_OWNER,
        ),
        ((grant("2026-08-20"),), PastAccess.CANNOT_SAY),
        ((grant("2026-03-01", OWNER_REASON), GONE), PastAccess.LOST),
        (
            (GONE, grant("2026-08-25", OWNER_REASON, granted="2026-08-22")),
            PastAccess.ENDED_BY_OWNER,
        ),
        (
            (grant("2026-08-20", "Removed by the owner? No owner decision recorded"),),
            PastAccess.LOST,
        ),
    ],
)
def test_past_access(grants: tuple[Any, ...], expected: PastAccess) -> None:
    assert past_access(grants, "RES-1", CONFIG) is expected


@pytest.mark.parametrize(
    ("action", "code"),
    [
        ({"subject_id": "RES-2"}, CriticCode.WRONG_TARGET),
        ({"access_level": "read-only"}, CriticCode.WRONG_FIELDS),
        ({"approver_id": "EMP-1003"}, CriticCode.WRONG_FIELDS),
        ({"assignee_group": "GRP-IAM"}, CriticCode.WRONG_FIELDS),
        ({"state": "resolved_first_contact"}, CriticCode.WRONG_FIELDS),
        ({"article_id": "KB-1"}, CriticCode.WRONG_FIELDS),
        ({"deadline": "16:30"}, CriticCode.WRONG_FIELDS),
    ],
)
def test_request_with_a_wrong_field_is_refused(action: dict[str, Any], code: CriticCode) -> None:
    assert request_codes(action) == (code,)


@pytest.mark.parametrize(
    ("need", "code"),
    [
        ({"resource": detail("RES-1", "heard")}, CriticCode.WRONG_TARGET),
        ({"access_level": None}, CriticCode.WRONG_FIELDS),
        ({"deadline": detail("16:30")}, CriticCode.WRONG_FIELDS),
        ({"principal": detail("E10003")}, CriticCode.POLICY_MISMATCH),
    ],
    ids=["heard-only", "no-level", "deadline-dropped", "for-someone-else"],
)
def test_request_the_caller_did_not_make_is_refused(need: dict[str, Any], code: CriticCode) -> None:
    assert request_codes(need=need) == (code,)


def test_request_keeps_a_deadline_the_caller_agreed_to() -> None:
    assert request_codes({"deadline": "16:30"}, {"deadline": detail("16:30")}) == ()


def test_request_with_a_deadline_only_heard_is_refused() -> None:
    codes = request_codes({"deadline": "16:30"}, {"deadline": detail("16:30", "heard")})

    assert codes == (CriticCode.WRONG_FIELDS,)


def test_request_where_the_principal_is_the_caller_passes() -> None:
    assert request_codes(need={"principal": detail("E10001")}) == ()


def test_request_for_a_level_the_resource_does_not_have_is_refused() -> None:
    held = records().resource.model_copy(update={"access_levels": ("read-only",)})

    assert request_codes(resource=held) == (CriticCode.WRONG_FIELDS,)


@pytest.mark.parametrize(
    ("changes", "codes"),
    [
        ({}, (CriticCode.POLICY_MISMATCH,)),
        ({"state": "in_fulfillment"}, (CriticCode.POLICY_MISMATCH,)),
        ({"state": "closed"}, ()),
        ({"subject_id": "RES-2"}, ()),
        ({"type": "incident"}, ()),
    ],
)
def test_request_beside_another_ticket(
    changes: dict[str, object], codes: tuple[CriticCode, ...]
) -> None:
    assert request_codes(tickets=(ticket(**changes),)) == codes


@pytest.mark.parametrize(
    ("held", "codes"),
    [
        (grant(), ()),  # holds read-only and asks for contributor
        (grant(level="contributor"), (CriticCode.POLICY_MISMATCH,)),
        (GONE, (CriticCode.POLICY_MISMATCH,)),
        (grant("2026-08-20", OWNER_REASON), ()),
        (grant("2026-08-20", "Cleared by a script"), (CriticCode.MISSING_EVIDENCE,)),
    ],
)
def test_request_is_judged_by_the_entitlements(held: Any, codes: tuple[CriticCode, ...]) -> None:
    assert request_codes(entitlements=(held,)) == codes


def test_lost_access_that_follows_the_policy_passes() -> None:
    assert lost_codes() == ()


@pytest.mark.parametrize(
    "action",
    [
        {"assignee_group": "GRP-ACCESS"},
        {"state": "resolved_first_contact"},
        {"article_id": "KB-1"},
        {"deadline": "16:30"},
    ],
)
def test_lost_access_with_a_wrong_field_is_refused(action: dict[str, Any]) -> None:
    assert lost_codes(action) == (CriticCode.WRONG_FIELDS,)


def test_lost_access_to_another_resource_is_refused() -> None:
    assert lost_codes({"subject_id": "RES-2"}) == (CriticCode.WRONG_TARGET,)


@pytest.mark.parametrize(
    ("grants", "code"),
    [
        ((), CriticCode.POLICY_MISMATCH),
        ((grant(),), CriticCode.POLICY_MISMATCH),
        ((grant("2026-08-20", OWNER_REASON),), CriticCode.POLICY_MISMATCH),
        ((grant("2026-08-20"),), CriticCode.MISSING_EVIDENCE),
    ],
)
def test_lost_access_the_entitlements_do_not_show_is_refused(
    grants: tuple[Any, ...], code: CriticCode
) -> None:
    assert lost_codes(entitlements=grants) == (code,)


@pytest.mark.parametrize(
    ("changes", "codes"),
    [({"type": "incident", "state": "open"}, (CriticCode.POLICY_MISMATCH,)), ({}, ())],
    ids=["already-reported", "only-a-request"],
)
def test_lost_access_beside_another_ticket(
    changes: dict[str, object], codes: tuple[CriticCode, ...]
) -> None:
    assert lost_codes(tickets=(ticket(**changes),)) == codes


UNKNOWN = "Dropped while old groups were tidied away"
UNREAD = grant("2026-08-20", UNKNOWN)


@pytest.mark.parametrize(
    ("who", "expected"),
    [
        (WhoDecided.OWNER, PastAccess.ENDED_BY_OWNER),
        (WhoDecided.NOT_OWNER, PastAccess.LOST),
        (WhoDecided.UNCLEAR, PastAccess.CANNOT_SAY),
    ],
)
def test_past_access_takes_a_reading_for_a_reason_no_marker_matched(
    who: WhoDecided, expected: PastAccess
) -> None:
    assert past_access((UNREAD,), "RES-1", CONFIG, who) is expected


@pytest.mark.parametrize(
    ("given", "expected"),
    [(GONE, PastAccess.LOST), (grant("2026-08-20"), PastAccess.CANNOT_SAY)],
)
def test_past_access_a_reading_never_outweighs_the_markers_or_a_missing_reason(
    given: Any, expected: PastAccess
) -> None:
    assert past_access((given,), "RES-1", CONFIG, WhoDecided.OWNER) is expected


@pytest.mark.parametrize(
    ("grants", "expected"),
    [
        ((UNREAD,), UNKNOWN),
        ((GONE,), None),
        ((), None),
        ((grant("2026-08-20"),), None),
        ((UNREAD, grant()), None),  # held today, so how an earlier grant ended settles nothing
        ((grant("2026-03-01", UNKNOWN), GONE), None),
    ],
    ids=["unread", "read", "never-held", "no-reason", "held-today", "a-later-one-is-read"],
)
def test_unread_removal(grants: tuple[Any, ...], expected: str | None) -> None:
    assert unread_removal(grants, "RES-1", CONFIG) == expected
