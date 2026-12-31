"""The records the fake holds. A test builds a small set, or loads one from a dataset."""

from pydantic import Field, NaiveDatetime

from deskagent.contracts import (
    Article,
    Building,
    CallInfo,
    ClockTime,
    Component,
    ComponentId,
    Contract,
    Device,
    DeviceId,
    Employee,
    EmployeeId,
    Entitlement,
    Group,
    GroupId,
    IncidentRef,
    Policy,
    Queue,
    Resource,
    Service,
    ServiceId,
    Site,
    SiteId,
    Ticket,
)


class StoredIncident(Contract):
    """An incident as recorded. Whether it reads as open depends on the call's start time."""

    incident_ref: IncidentRef
    title: str
    component_id: ComponentId | None = None
    sites: tuple[SiteId, ...]
    opened_at: NaiveDatetime
    resolved_at: NaiveDatetime | None = None
    owner_group: GroupId
    # The service's documents do not say how this is written: a date and time, or a time of day.
    next_update: NaiveDatetime | ClockTime | None = None
    summary: str
    service_id: ServiceId | None = None
    affected_count: int | None = None


class FakeWorld(Contract):
    calls: tuple[CallInfo, ...] = ()
    sites: tuple[Site, ...] = ()
    buildings: tuple[Building, ...] = ()
    components: tuple[Component, ...] = ()
    services: tuple[Service, ...] = ()
    employees: tuple[Employee, ...] = ()
    device_ids: dict[EmployeeId, tuple[DeviceId, ...]] = Field(default_factory=dict)
    devices: tuple[Device, ...] = ()
    resources: tuple[Resource, ...] = ()
    entitlements: tuple[Entitlement, ...] = ()
    tickets: tuple[Ticket, ...] = ()
    incidents: tuple[StoredIncident, ...] = ()
    articles: tuple[Article, ...] = ()
    groups: tuple[Group, ...] = ()
    queues: tuple[Queue, ...] = ()
    policies: tuple[Policy, ...] = ()
