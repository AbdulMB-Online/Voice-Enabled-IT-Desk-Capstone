import pytest
from support.call_agents import SIGNED_IN, detail, the_facts

from deskagent.contracts import TriageRequest
from deskagent.domain.call.progress import question_of


def test_question_of_a_new_revision_with_the_same_details_is_the_same() -> None:
    first = the_facts({"resource": detail("RES-1")}, revision=1)
    second = the_facts({"resource": {**detail("RES-1"), "turn": 9}}, revision=2)

    assert question_of(TriageRequest(facts=first, need_number=1)) == question_of(
        TriageRequest(facts=second, need_number=1)
    )


@pytest.mark.parametrize(
    "change",
    [
        {"facts": the_facts({"resource": detail("RES-2")})},
        {"identity": SIGNED_IN},
        {"declined": True},
    ],
)
def test_question_of_anything_learned_is_different(change: dict[str, object]) -> None:
    request = TriageRequest(facts=the_facts({"resource": detail("RES-1")}), need_number=1)

    assert question_of(request) != question_of(request.model_copy(update=change))
