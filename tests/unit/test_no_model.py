"""Until VOI-7 there is no model, and asking for one must never give an answer."""

import pytest

from deskagent.adapters.no_model import NoModel
from deskagent.contracts import Agent, CallContext, CallId, ModelRole
from deskagent.domain.triage.symptom import SymptomQuestion, SymptomReply
from deskagent.ports import ModelUnavailable


async def test_no_model_never_answers() -> None:
    context = CallContext(call_id=CallId("CALL-1"), client=Agent.TRIAGE)
    question = SymptomQuestion(text="it will not save", codes=("save_failure",))

    with pytest.raises(ModelUnavailable):
        await NoModel().complete(context, ModelRole.TRIAGE, "symptom", question, SymptomReply)
