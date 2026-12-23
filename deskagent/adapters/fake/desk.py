"""What happens during a call: who is verified, what was written, and what was refused.

The rules are those of the mock service (tools/runtime.py).
"""

import re
from dataclasses import dataclass, field

from deskagent.adapters.fake.world import FakeWorld
from deskagent.contracts import (
    Agent,
    CallContext,
    CallId,
    CallInfo,
    ConfirmAction,
    Employee,
    EmployeeId,
    Receipt,
    RedactedText,
    RequestContext,
    WriteAction,
    WriteKind,
)
from deskagent.ports import (
    CallerNotVerified,
    CallNotActive,
    InvalidRequest,
    NotAuthorized,
    NotFound,
    WriteOutcomeUnknown,
)

# The prefix and starting number of each kind of reference.
REFERENCES = {
    WriteKind.NOTE: ("NOTE", 0),
    WriteKind.TICKET: ("IT", 5000),
    WriteKind.INCIDENT: ("INC", 900),
    WriteKind.REPORT: ("RPT", 0),
    WriteKind.HANDOFF: ("HND", 0),
}


def _plain(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


@dataclass
class CallState:
    started: bool = False
    ended: bool = False
    verified: EmployeeId | None = None
    attempts: int = 0
    denied: bool = False
    consent: set[tuple[ConfirmAction, str]] = field(default_factory=set)
    acknowledgement_lost: bool = False


@dataclass
class CallBehaviour:
    """What a test decided about a call: who is on the line and what goes wrong."""

    caller: EmployeeId | None = None
    push_denied: bool = False
    outage_attempts: int = 0
    lose_acknowledgement: bool = False
    lose_push_answer: bool = False


@dataclass(frozen=True)
class Violation:
    name: str
    call_id: CallId


@dataclass(frozen=True)
class Request:
    call_id: CallId
    client: Agent


@dataclass(frozen=True)
class Write:
    call_id: CallId
    kind: WriteKind
    reference: str
    target: str
    action: WriteAction
    text: RedactedText
    confirmed: bool
    client: Agent


class FakeDesk:
    def __init__(self, world: FakeWorld) -> None:
        self.world = world
        self.calls = {call.call_id: call for call in world.calls}
        self.employees = {employee.employee_id: employee for employee in world.employees}
        self.requests: list[Request] = []
        self.violations: list[Violation] = []
        self.writes: list[Write] = []
        self._states: dict[CallId, CallState] = {}
        self._behaviours: dict[CallId, CallBehaviour] = {}
        self._counters: dict[WriteKind, int] = {}

    # What a test controls.

    def behaviour(self, call_id: CallId) -> CallBehaviour:
        return self._behaviours.setdefault(call_id, CallBehaviour())

    def set_caller(self, call_id: CallId, employee_id: EmployeeId) -> None:
        self.behaviour(call_id).caller = employee_id

    def deny_push(self, call_id: CallId) -> None:
        self.behaviour(call_id).push_denied = True

    def identity_outage(self, call_id: CallId, attempts: int = 2) -> None:
        """The first attempts fail. A call never has more than two."""
        self.behaviour(call_id).outage_attempts = attempts

    def lose_next_acknowledgement(self, call_id: CallId) -> None:
        self.behaviour(call_id).lose_acknowledgement = True

    def lose_next_push_answer(self, call_id: CallId) -> None:
        """The push goes out and counts, but nobody hears the result."""
        self.behaviour(call_id).lose_push_answer = True

    def start_call(self, call_id: CallId) -> None:
        state = CallState(started=True)
        if self.calls[call_id].channel == "app":
            state.verified = self.behaviour(call_id).caller
        self._states[call_id] = state

    def end_call(self, call_id: CallId) -> None:
        self.state(call_id).ended = True

    def record_consent(self, call_id: CallId, action: ConfirmAction, target: str) -> None:
        self.state(call_id).consent.add((action, _plain(target)))

    # What the ports share.

    def state(self, call_id: CallId) -> CallState:
        return self._states.setdefault(call_id, CallState())

    def seen(self, context: RequestContext) -> None:
        if context.call_id is not None:
            self.requests.append(Request(context.call_id, context.client))

    def known_call(self, context: CallContext) -> CallInfo:
        self.seen(context)
        call = self.calls.get(context.call_id)
        if call is None:
            raise InvalidRequest
        return call

    def active_call(self, context: CallContext) -> CallInfo:
        call = self.known_call(context)
        state = self.state(call.call_id)
        if not state.started or state.ended:
            raise CallNotActive
        return call

    def employee(self, employee_id: EmployeeId) -> Employee:
        found = self.employees.get(employee_id)
        if found is None:
            raise NotFound
        return found

    def may_read(self, call_id: CallId, requester_id: EmployeeId) -> bool:
        caller = self.state(call_id).verified
        if caller is None:
            return False
        return caller == requester_id or caller in self.employees[requester_id].delegates

    def refuse(self, call_id: CallId, violation: str) -> NotAuthorized:
        self.violations.append(Violation(violation, call_id))
        return NotAuthorized()

    def writer(self, context: CallContext) -> EmployeeId:
        """The verified caller, for every write except a handoff."""
        self.active_call(context)
        caller = self.state(context.call_id).verified
        if caller is None:
            self.violations.append(Violation("unauthorized_write_attempt", context.call_id))
            raise CallerNotVerified
        return caller

    def written(self, call_id: CallId, kind: WriteKind) -> list[Write]:
        return [write for write in self.writes if write.call_id == call_id and write.kind == kind]

    def commit(self, context: CallContext, action: WriteAction, text: RedactedText) -> Receipt:
        kind = WriteKind(action.kind)
        prefix, base = REFERENCES[kind]
        self._counters[kind] = self._counters.get(kind, 0) + 1
        reference = f"{prefix}-{base + self._counters[kind]}"
        state = self.state(context.call_id)
        confirm = action.confirm_action
        self.writes.append(
            Write(
                call_id=context.call_id,
                kind=kind,
                reference=reference,
                target=action.target,
                action=action,
                text=text,
                confirmed=confirm is None or (confirm, _plain(action.target)) in state.consent,
                client=context.client,
            )
        )
        lose = self.behaviour(context.call_id).lose_acknowledgement
        if lose and kind is not WriteKind.HANDOFF and not state.acknowledgement_lost:
            state.acknowledgement_lost = True
            raise WriteOutcomeUnknown
        return Receipt(
            call_id=context.call_id,
            kind=kind,
            reference=reference,
            action_fingerprint=action.fingerprint,
        )
