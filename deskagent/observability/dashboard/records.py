"""What the dashboard reads of a run. The next module takes only what may be shown."""

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from deskagent.contracts import CallCheckpoint, RunInfo, TraceEvent
from deskagent.observability.persistence_report import RunHistory


class _Reported(BaseModel):
    """The checker is the client's, so what it adds later is ignored."""

    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)


class Checks(_Reported):
    outcome: bool


class Written(_Reported):
    """A record the service took."""

    kind: str
    target: str | None = None


class Expected(_Reported):
    """A record the labels say the call should have made.

    Every field the labels give is kept, and two of these are the same only when all of them
    are: two runs may share their call IDs and expect a note on other tickets."""

    model_config = ConfigDict(frozen=True, extra="allow", hide_input_in_errors=True)

    kind: str
    incident_ref: str | None = None
    approver_id: str | None = None


class CheckedCall(_Reported):
    call_id: str
    checks: Checks
    violations: tuple[str, ...]
    facts: dict[str, bool] = {}
    writes: tuple[Written, ...] = ()
    expected_writes: tuple[Expected, ...] = ()


class CheckerReport(_Reported):
    unattributed_violations: int
    per_call: tuple[CheckedCall, ...]
    passed: bool | None = None  # every gate
    metrics: dict[str, float | None] = {}


@dataclass(frozen=True)
class ServiceCall:
    """What the service recorded of one call. Nothing that was said is kept, only counted."""

    call_id: str
    words: int  # said by the desk and the caller
    instructed: bool  # the caller was talked through an article's steps
    approvers: tuple[str, ...]  # of the access requests written


@dataclass(frozen=True)
class ServiceRecords:
    calls: tuple[ServiceCall, ...]


@dataclass(frozen=True)
class RunRecords:
    info: RunInfo
    calls: tuple[CallCheckpoint, ...]
    events: tuple[TraceEvent, ...]
    history: RunHistory | None = None
    report: CheckerReport | None = None
    service: ServiceRecords | None = None
    problems: tuple[str, ...] = ()  # what could not be read
    live_calls: tuple["RunRecords", ...] = ()  # made apart from this run, for their reply times


@dataclass(frozen=True)
class NamedRun:
    name: str
    run: RunRecords


@dataclass(frozen=True)
class Beside:
    """What a run's page shows from other folders."""

    live_calls: tuple[RunRecords, ...] = ()
    compared: tuple[NamedRun, ...] = ()
    problems: tuple[str, ...] = ()
