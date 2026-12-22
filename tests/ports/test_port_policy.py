import pytest
from support.harness import Harness

from deskagent.contracts import Agent, PolicyId, PolicySummary, RequestContext
from deskagent.ports import NotFound

CTX = RequestContext(client=Agent.TRIAGE)
POLICY = PolicyId("DESK-TEST-2026")


async def test_policy_list_takes_titles_from_the_first_line(harness: Harness) -> None:
    listed = await harness.ports.policy.policies(CTX)

    assert listed == (PolicySummary(policy_id=POLICY, title="Test policy"),)


async def test_policy_text_is_returned_unchanged(harness: Harness) -> None:
    policy = await harness.ports.policy.policy(CTX, POLICY)

    assert policy.text == "# Test policy\nPolicy ID: DESK-TEST-2026.\nBody text."


async def test_unknown_policy_raises_not_found(harness: Harness) -> None:
    with pytest.raises(NotFound):
        await harness.ports.policy.policy(CTX, PolicyId("DESK-NONE"))
