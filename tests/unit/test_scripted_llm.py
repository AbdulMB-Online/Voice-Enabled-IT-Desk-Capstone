import pytest

from deskagent.adapters.fake import ScriptedLLM, UnexpectedModelCall
from deskagent.contracts import Agent, CallContext, CallId, Contract, ModelRole
from deskagent.ports import PortError

CTX = CallContext(call_id=CallId("CALL-1"), client=Agent.TRIAGE)


class Question(Contract):
    about: str


class Answer(Contract):
    text: str


class Other(Contract):
    text: str


QUESTION = Question(about="symptom")


def scripted() -> ScriptedLLM:
    llm = ScriptedLLM()
    llm.expect(ModelRole.TRIAGE, "symptom", Answer(text="save"), data=QUESTION)
    return llm


async def test_scripted_llm_call_nobody_expected_fails() -> None:
    with pytest.raises(UnexpectedModelCall):
        await ScriptedLLM().complete(CTX, ModelRole.TRIAGE, "symptom", QUESTION, Answer)


@pytest.mark.parametrize(
    ("role", "prompt", "data", "schema"),
    [
        (ModelRole.CRITIC, "symptom", QUESTION, Answer),
        (ModelRole.TRIAGE, "other", QUESTION, Answer),
        (ModelRole.TRIAGE, "symptom", Question(about="site"), Answer),
        (ModelRole.TRIAGE, "symptom", QUESTION, Other),
    ],
    ids=["role", "prompt", "data", "reply shape"],
)
async def test_scripted_llm_call_that_differs_from_the_expectation_fails(
    role: ModelRole, prompt: str, data: Question, schema: type[Contract]
) -> None:
    with pytest.raises(UnexpectedModelCall):
        await scripted().complete(CTX, role, prompt, data, schema)


async def test_scripted_llm_takes_expectations_in_order() -> None:
    llm = scripted()
    llm.expect(ModelRole.SUMMARY, "note", Answer(text="done"))

    with pytest.raises(UnexpectedModelCall):
        await llm.complete(CTX, ModelRole.SUMMARY, "note", QUESTION, Answer)


async def test_scripted_llm_records_what_was_asked() -> None:
    llm = scripted()

    await llm.complete(CTX, ModelRole.TRIAGE, "symptom", QUESTION, Answer)

    assert [(call.context, call.prompt, call.data) for call in llm.calls] == [
        (CTX, "symptom", QUESTION)
    ]


def test_scripted_llm_lists_expectations_that_were_never_used() -> None:
    assert [expected.prompt for expected in scripted().unused] == ["symptom"]


def test_scripted_llm_mismatch_is_not_an_error_an_agent_would_recover_from() -> None:
    assert not issubclass(UnexpectedModelCall, PortError)
