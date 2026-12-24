"""Stand-ins for agents that are not built yet. Each does the safe thing: the call is handed off.

They read nothing, push nothing and approve nothing. A run says which were used. The Critic is
replaced by VOI-10.
"""

from deskagent.contracts import (
    CriticCode,
    CriticVerdict,
    ReviewRequest,
)
from deskagent.ports import AgentPorts


class StandInCritic:
    """Refuses everything. With no Critic, nothing is written."""

    def __init__(self, ports: AgentPorts) -> None:
        self._approvals = ports.approvals

    async def review(self, request: ReviewRequest) -> CriticVerdict:
        verdict = CriticVerdict(
            proposal_fingerprint=request.proposal.fingerprint,
            approved=False,
            codes=(CriticCode.MISSING_EVIDENCE,),
        )
        await self._approvals.critic_answered(request.proposal, verdict)
        return verdict
