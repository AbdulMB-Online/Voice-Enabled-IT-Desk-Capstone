import pytest
from pydantic import ValidationError

from deskagent.contracts import Agent, CallContext, CallId, RequestContext


def test_request_context_can_be_made_outside_a_call() -> None:
    assert RequestContext(client=Agent.TRIAGE).call_id is None


def test_call_context_without_a_call_is_refused() -> None:
    with pytest.raises(ValidationError):
        CallContext.model_validate({"client": "triage"})


def test_call_context_serves_where_a_request_context_is_wanted() -> None:
    assert isinstance(CallContext(client=Agent.TRIAGE, call_id=CallId("C")), RequestContext)


def test_context_without_an_agent_is_refused() -> None:
    with pytest.raises(ValidationError):
        RequestContext.model_validate({})
