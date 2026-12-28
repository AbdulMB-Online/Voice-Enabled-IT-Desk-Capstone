"""One of each record a call leaves behind."""

from datetime import datetime

from deskagent.contracts import (
    Agent,
    CallId,
    CallRecord,
    CaseSignature,
    CaseType,
    LookupStep,
    Outcome,
    RecordKind,
    RequestTrace,
    ResolutionStep,
    StepKind,
    StepResult,
    TraceEvent,
)

AT = datetime(2026, 9, 3, 13, 4)
CALL = CallId("CALL-1")
STEP = ResolutionStep(
    seq=1,
    at=AT,
    actor=Agent.TRIAGE,
    detail=LookupStep(kind=StepKind.LOOKUP, record=RecordKind.TICKET, record_id="IT-1"),
    result=StepResult.OK,
)
RECORD = CallRecord(
    call_id=CALL,
    started_at=AT,
    signature=CaseSignature(
        case_type=CaseType.INCIDENT, outcome=Outcome.OPEN_INCIDENT, resolved=False
    ),
)
EVENT = TraceEvent(
    call_id=CALL, client=Agent.TRIAGE, at=AT, detail=RequestTrace(operation="read", result="200")
)
