"""The records the service gives out, with only the fields docs/API.md and the data show."""

from datetime import date, datetime

from pydantic import ConfigDict, Field, NaiveDatetime

from deskagent.contracts.base import Blank, ClockTime, Contract
from deskagent.contracts.enums import (
    AccessLevel,
    ArticleStatus,
    Channel,
    IdentityMethod,
    IncidentStatus,
    PushResult,
    TicketType,
)
from deskagent.contracts.events import CallerEvent
from deskagent.contracts.ids import (
    ArticleId,
    BuildingId,
    CallId,
    ComponentId,
    DeviceId,
    EmployeeId,
    EmployeeNumber,
    GroupId,
    IncidentRef,
    NoteId,
    PolicyId,
    QueueId,
    ReportId,
    ResourceId,
    ServiceId,
    SiteId,
    TicketRef,
)


class Record(Contract):
    """A contract that ignores what it does not model, so a new field stops no call."""

    model_config = ConfigDict(extra="ignore")


class CallInfo(Record):
    call_id: CallId
    started_at: NaiveDatetime
    channel: Channel


class CallStatus(CallInfo):
    started: bool
    ended: bool
    verified_employee_id: EmployeeId | None = None


class Session(Record):
    """The app's signed-in employee, verified from the start."""

    employee_id: EmployeeId
    verified: bool


class CallStart(Record):
    call_id: CallId
    started_at: NaiveDatetime
    channel: Channel
    session: Session | None = None
    events: tuple[CallerEvent, ...]


class VerificationReply(Record):
    result: PushResult
    method: IdentityMethod
    employee_id: EmployeeId


class OutOfOffice(Record):
    start: date = Field(alias="from")
    end: date = Field(alias="to")
    delegate_approver: EmployeeId | None = None


class Employee(Record):
    employee_id: EmployeeId
    employee_number: EmployeeNumber
    name: str
    site_id: SiteId
    building_id: BuildingId
    department: str
    title: str
    delegates: tuple[EmployeeId, ...] = ()
    out_of_office: OutOfOffice | None = None


class EmployeeMatches(Record):
    results: tuple[Employee, ...]
    truncated: bool = False


class Building(Record):
    building_id: BuildingId
    name: str
    site_id: SiteId


class Site(Record):
    site_id: SiteId
    name: str
    buildings: tuple[Building, ...] = ()


class Component(Record):
    component_id: ComponentId
    name: str
    depends_on: tuple[ComponentId, ...]
    sites: tuple[SiteId, ...]
    owner_group: GroupId


class Service(Record):
    service_id: ServiceId
    name: str
    depends_on: tuple[ComponentId, ...]
    owner_group: GroupId


class ServiceMatches(Record):
    results: tuple[Service, ...]
    truncated: bool = False


class Resource(Record):
    resource_id: ResourceId
    name: str
    service_id: ServiceId
    owner_id: EmployeeId
    access_levels: tuple[AccessLevel, ...]
    migration_wave: int


class ResourceMatches(Record):
    results: tuple[Resource, ...]
    truncated: bool = False


class Group(Record):
    group_id: GroupId
    name: str


class Queue(Record):
    queue_id: QueueId
    name: str


class RoutingTargets(Record):
    groups: tuple[Group, ...]
    queues: tuple[Queue, ...]


class IncidentSummary(Record):
    incident_ref: IncidentRef
    title: str
    component_id: ComponentId | None = None
    sites: tuple[SiteId, ...]
    opened_at: NaiveDatetime
    resolved_at: NaiveDatetime | None = None
    status: IncidentStatus


class IncidentReport(Record):
    report_id: ReportId
    affected_count: int
    site_id: SiteId | None = None
    note: Blank


class Incident(IncidentSummary):
    summary: Blank
    owner_group: GroupId
    # The service's documents do not say how this is written: a date and time, or a time of day.
    next_update: NaiveDatetime | ClockTime | None = None
    reports: tuple[IncidentReport, ...] = ()
    # Only on an incident the desk opened itself.
    service_id: ServiceId | None = None
    affected_count: int | None = None


class ArticleSummary(Record):
    kb_id: ArticleId
    title: str
    service_id: ServiceId
    status: ArticleStatus


class Article(ArticleSummary):
    text: str


class PolicySummary(Record):
    policy_id: PolicyId
    title: str


class Policy(Record):
    policy_id: PolicyId
    text: str


class TicketNote(Record):
    note_id: NoteId
    at: datetime
    text: Blank


class Ticket(Record):
    ticket_ref: TicketRef
    type: TicketType
    requester_id: EmployeeId
    subject_id: ResourceId | ServiceId
    access_level: AccessLevel | None = None
    state: str  # the service's own words, such as pending_owner
    assignee_group: GroupId
    approver_id: EmployeeId | None = None
    created_at: NaiveDatetime
    summary: Blank
    notes: tuple[TicketNote, ...] = ()
    article_id: ArticleId | None = None
    deadline: str | None = None


class TicketRouting(Record):
    ticket_ref: TicketRef
    requester_id: EmployeeId


class Entitlement(Record):
    employee_id: EmployeeId
    resource_id: ResourceId
    level: AccessLevel
    granted: date
    removed: date | None = None
    removed_reason: str | None = None


class Device(Record):
    device_id: DeviceId
    owner_id: EmployeeId
    model: str
    image: str
