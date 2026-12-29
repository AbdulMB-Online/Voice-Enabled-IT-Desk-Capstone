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


class CheckedCall(_Reported):
    call_id: str
    checks: Checks
    violations: tuple[str, ...]


class CheckerReport(_Reported):
    unattributed_violations: int
    per_call: tuple[CheckedCall, ...]


@dataclass(frozen=True)
class RunRecords:
    info: RunInfo
    calls: tuple[CallCheckpoint, ...]
    events: tuple[TraceEvent, ...]
    history: RunHistory | None = None
    report: CheckerReport | None = None
    problems: tuple[str, ...] = ()  # what could not be read
