from support.policies import NEW_ID, OLD_ID, OTHER_ID, TEXTS, rule_file_data

from deskagent.contracts import Agent, Policy, PolicyId, PolicySummary, RequestContext
from deskagent.policy.loader import load_snapshot
from deskagent.policy.rules import RuleFile
from deskagent.ports import NotFound, ServiceUnreachable

RULES = RuleFile.model_validate(rule_file_data())


class Reader:
    """A policy reader that serves some texts, and fails on some."""

    def __init__(self, texts: dict[str, str], unreachable: bool = False) -> None:
        self._texts = texts
        self._unreachable = unreachable
        self.asked_as: list[Agent] = []
        self.asked_for: list[str] = []

    async def policies(self, context: RequestContext) -> tuple[PolicySummary, ...]:
        raise AssertionError("the loader reads by ID, not by list")

    async def policy(self, context: RequestContext, policy_id: PolicyId) -> Policy:
        self.asked_as.append(context.client)
        self.asked_for.append(policy_id)
        if self._unreachable:
            raise ServiceUnreachable
        if policy_id not in self._texts:
            raise NotFound
        return Policy(policy_id=policy_id, text=self._texts[policy_id])


async def test_load_snapshot_reads_every_policy_in_the_rule_file() -> None:
    snapshot = await load_snapshot(Reader(TEXTS), RULES)

    assert set(snapshot.sections) == {OLD_ID, NEW_ID, OTHER_ID}


async def test_load_snapshot_reads_as_triage() -> None:
    reader = Reader(TEXTS)

    await load_snapshot(reader, RULES)

    assert set(reader.asked_as) == {Agent.TRIAGE}


async def test_load_snapshot_reads_only_the_policies_the_rule_file_names() -> None:
    reader = Reader({**TEXTS, "DESK-OTHER-9999": "# X"})

    await load_snapshot(reader, RULES)

    assert sorted(reader.asked_for) == sorted([OLD_ID, NEW_ID, OTHER_ID])


async def test_load_snapshot_missing_policy_is_left_out_and_the_rest_kept() -> None:
    snapshot = await load_snapshot(Reader({OLD_ID: TEXTS[OLD_ID], NEW_ID: TEXTS[NEW_ID]}), RULES)

    assert set(snapshot.sections) == {OLD_ID, NEW_ID}


async def test_load_snapshot_service_down_gives_an_empty_snapshot() -> None:
    snapshot = await load_snapshot(Reader(TEXTS, unreachable=True), RULES)

    assert snapshot.sections == {}
