"""The five writes the desk can make, and the fingerprints approvals are tied to."""

import hashlib
import json
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Tag, TypeAdapter, model_validator

from deskagent.contracts.base import ClockTime, Contract, Count, RedactedText, discriminate
from deskagent.contracts.enums import (
    AccessLevel,
    ConfirmAction,
    TicketState,
    TicketType,
)
from deskagent.contracts.ids import (
    ArticleId,
    CallId,
    EmployeeId,
    GroupId,
    IncidentRef,
    QueueId,
    ResourceId,
    ServiceId,
    SiteId,
    TicketRef,
)


def _fingerprint(model: BaseModel) -> str:
    canonical = json.dumps(model.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class _Write(Contract):
    @property
    def fingerprint(self) -> str:
        """Identifies the exact action and fields. The caller's yes is tied to this."""
        return _fingerprint(self)


class NoteAction(_Write):
    kind: Literal["note"] = "note"
    ticket_ref: TicketRef

    @property
    def confirm_action(self) -> ConfirmAction:
        return ConfirmAction.ADD_NOTE

    @property
    def target(self) -> str:
        return self.ticket_ref


class TicketAction(_Write):
    kind: Literal["ticket"] = "ticket"
    type: TicketType
    requester_id: EmployeeId
    subject_id: ResourceId | ServiceId
    assignee_group: GroupId
    access_level: AccessLevel | None = None
    approver_id: EmployeeId | None = None
    state: TicketState = TicketState.OPEN
    article_id: ArticleId | None = None
    deadline: ClockTime | None = None

    @model_validator(mode="after")
    def _approval_details_match_the_type(self) -> Self:
        given = (self.access_level is not None, self.approver_id is not None)
        if self.type is TicketType.REQUEST and not all(given):
            raise ValueError("a request needs an access level and an approver")
        if self.type is TicketType.INCIDENT and any(given):
            raise ValueError("an incident ticket has no access level or approver")
        return self

    @property
    def confirm_action(self) -> ConfirmAction:
        return ConfirmAction.CREATE_TICKET

    @property
    def target(self) -> str:
        return self.subject_id


class IncidentAction(_Write):
    kind: Literal["incident"] = "incident"
    service_id: ServiceId
    site_id: SiteId
    affected_count: Count

    @property
    def confirm_action(self) -> ConfirmAction:
        return ConfirmAction.OPEN_INCIDENT

    @property
    def target(self) -> str:
        return self.service_id


class ReportAction(_Write):
    kind: Literal["report"] = "report"
    incident_ref: IncidentRef
    affected_count: Count
    site_id: SiteId | None = None

    @property
    def confirm_action(self) -> ConfirmAction:
        return ConfirmAction.LINK_INCIDENT

    @property
    def target(self) -> str:
        return self.incident_ref


class HandoffAction(_Write):
    kind: Literal["handoff"] = "handoff"
    queue: QueueId

    @property
    def confirm_action(self) -> None:
        """A handoff needs no confirmation and no Critic, so it can always be made."""
        return None

    @property
    def target(self) -> str:
        return self.queue


ConfirmableWrite = Annotated[
    Annotated[NoteAction, Tag("note")]
    | Annotated[TicketAction, Tag("ticket")]
    | Annotated[IncidentAction, Tag("incident")]
    | Annotated[ReportAction, Tag("report")],
    discriminate("kind"),
]
WriteAction = Annotated[
    Annotated[NoteAction, Tag("note")]
    | Annotated[TicketAction, Tag("ticket")]
    | Annotated[IncidentAction, Tag("incident")]
    | Annotated[ReportAction, Tag("report")]
    | Annotated[HandoffAction, Tag("handoff")],
    discriminate("kind"),
]
WRITE_ACTION: TypeAdapter[WriteAction] = TypeAdapter(
    WriteAction, config=ConfigDict(hide_input_in_errors=True)
)


class WriteProposal(Contract):
    """What Ticket is about to write. The text is the note, report or summary."""

    call_id: CallId
    need_number: Count
    facts_revision: Count
    action: WriteAction
    text: RedactedText

    @property
    def fingerprint(self) -> str:
        """Covers the text too. The Critic's approval is tied to this."""
        return _fingerprint(self)
