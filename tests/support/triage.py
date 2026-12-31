"""Builders for the Triage decision tests."""

from datetime import date, datetime

from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import (
    AccessLevel,
    Employee,
    EmployeeId,
    GroupId,
    Resource,
    ResourceId,
    Ticket,
    TicketType,
)
from deskagent.domain.triage.config import TriageConfig

ANA, OWNER, COVER = EmployeeId("EMP-1"), EmployeeId("EMP-5"), EmployeeId("EMP-9")
RES = ResourceId("RES-1")
CALL_DATE = date(2026, 11, 9)

CONFIG = TriageConfig(
    open_states=frozenset({"pending_owner", "in_fulfillment", "open"}),
    no_decision_markers=frozenset(
        {
            "no owner decision recorded",
            "without a decision by the owner",
            "cleanup job",
            "directory resync",
        }
    ),
    owner_decision_markers=frozenset(
        {
            "removed by the workspace owner",
            "removed by workspace owner",
            "removed by the owner",
            "owner removed",
            "ended by the workspace owner",
        }
    ),
    status_words=frozenset({"status", "check"}),
    access_words=frozenset({"access", "into"}),
    own_ticket_phrases=frozenset({"my request", "ticket i opened"}),
    workspace_words=frozenset({"workspace"}),
    permission_words=frozenset({"permission", "permissions"}),
    access_group=GroupId("GRP-ACCESS"),
    iam_group=GroupId("GRP-IAM"),
    desk_group=GroupId("GRP-DESK"),
    symptom_codes=frozenset({"save_failure", "slow_response"}),
    codes_not_compared=frozenset(),
    security=load_triage_config().security,
)


def resource(levels: tuple[AccessLevel, ...] = (AccessLevel.READ_ONLY, AccessLevel.CONTRIBUTOR)):
    return Resource.model_validate(
        {
            "resource_id": RES,
            "name": "Larch Field",
            "service_id": "SVC-1",
            "owner_id": OWNER,
            "access_levels": levels,
            "migration_wave": 2,
        }
    )


def employee(
    ref: EmployeeId = OWNER,
    leave: dict[str, object] | None = None,
    delegates: tuple[str, ...] = (),
) -> Employee:
    return Employee.model_validate(
        {
            "employee_id": ref,
            "employee_number": "E5",
            "name": "Someone",
            "site_id": "SITE-1",
            "building_id": "BLD-1",
            "department": "d",
            "title": "t",
            "out_of_office": leave,
            "delegates": delegates,
        }
    )


def ticket(
    ref: str = "IT-1",
    *,
    state: str = "pending_owner",
    requester: EmployeeId = ANA,
    subject: str = RES,
    group: str = "GRP-ACCESS",
) -> Ticket:
    return Ticket.model_validate(
        {
            "ticket_ref": ref,
            "type": TicketType.REQUEST,
            "requester_id": requester,
            "subject_id": subject,
            "state": state,
            "assignee_group": group,
            "created_at": datetime(2026, 8, 1, 9, 0),
            "summary": "s",
        }
    )
