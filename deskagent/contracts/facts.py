"""What Conversation knows about a call: shared details once, then one entry per need."""

from typing import Generic, TypeVar

from pydantic import Field, NaiveDatetime, field_validator

from deskagent.contracts.base import ClockTime, Contract, Count, RedactedText
from deskagent.contracts.enums import AccessLevel, Channel, DetailStatus
from deskagent.contracts.ids import (
    BuildingId,
    CallId,
    DeviceId,
    EmployeeNumber,
    ResourceId,
    ServiceId,
    SiteId,
    TicketRef,
)

ValueT = TypeVar("ValueT")


class Detail(Contract, Generic[ValueT]):
    value: ValueT
    status: DetailStatus
    turn: int = Field(ge=0)

    @property
    def confirmed(self) -> bool:
        return self.status is DetailStatus.CONFIRMED


class Location(Contract):
    """Where the caller is today, which can differ from their home office."""

    site_id: SiteId
    building_id: BuildingId | None = None


class Need(Contract):
    number: Count
    statement: RedactedText
    resource: Detail[ResourceId] | None = None
    access_level: Detail[AccessLevel] | None = None
    service: Detail[ServiceId] | None = None
    symptom: Detail[RedactedText] | None = None
    scope: Detail[Count] | None = None
    worked_before: Detail[bool] | None = None
    deadline: Detail[ClockTime] | None = None
    ticket_ref: Detail[TicketRef] | None = None
    principal: Detail[EmployeeNumber] | None = None
    device: Detail[DeviceId] | None = None


class CallFacts(Contract):
    call_id: CallId
    revision: Count
    channel: Channel
    started_at: NaiveDatetime
    employee_number: Detail[EmployeeNumber] | None = None
    location: Detail[Location] | None = None
    needs: tuple[Need, ...] = ()

    @field_validator("needs")
    @classmethod
    def _numbers_are_unique(cls, needs: tuple[Need, ...]) -> tuple[Need, ...]:
        if len({need.number for need in needs}) != len(needs):
            raise ValueError("need numbers must be unique")
        return needs
