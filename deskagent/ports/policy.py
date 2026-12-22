"""Policy text. Which version applies is decided by the policy module, not here."""

from typing import Protocol

from deskagent.contracts import Policy, PolicyId, PolicySummary, RequestContext


class PolicyReader(Protocol):
    async def policies(self, context: RequestContext) -> tuple[PolicySummary, ...]: ...

    async def policy(self, context: RequestContext, policy_id: PolicyId) -> Policy: ...
