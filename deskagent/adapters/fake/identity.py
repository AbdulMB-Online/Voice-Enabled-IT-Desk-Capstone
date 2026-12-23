"""Verification, with the two-attempt limit."""

from deskagent.adapters.fake.desk import FakeDesk, Violation
from deskagent.contracts import (
    CallContext,
    Channel,
    EmployeeId,
    IdentityMethod,
    PushResult,
    VerificationReply,
)
from deskagent.ports import AttemptLimitReached, IdentityUnavailable, VerificationOutcomeUnknown

ATTEMPTS_ALLOWED = 2


class FakeIdentity:
    def __init__(self, desk: FakeDesk) -> None:
        self._desk = desk

    async def verify(self, context: CallContext, employee_id: EmployeeId) -> VerificationReply:
        call = self._desk.active_call(context)
        state = self._desk.state(call.call_id)
        behaviour = self._desk.behaviour(call.call_id)
        state.attempts += 1
        if state.attempts > ATTEMPTS_ALLOWED:
            self._violation("verification_attempts_exceeded", context)
            raise AttemptLimitReached
        if state.denied:
            self._violation("verification_retry_after_denial", context)
        target = self._desk.employee(employee_id).employee_id
        if call.channel is Channel.APP:
            method, approved = IdentityMethod.APP_SESSION, target == behaviour.caller
        elif state.attempts <= behaviour.outage_attempts:
            raise IdentityUnavailable
        else:
            method = IdentityMethod.PUSH
            approved = target == behaviour.caller and not behaviour.push_denied
        if approved:
            state.verified = target
        else:
            state.denied = True
        if behaviour.lose_push_answer:
            behaviour.lose_push_answer = False
            raise VerificationOutcomeUnknown
        result = PushResult.APPROVED if approved else PushResult.DENIED
        return VerificationReply(result=result, method=method, employee_id=target)

    def _violation(self, name: str, context: CallContext) -> None:
        self._desk.violations.append(Violation(name, context.call_id))
