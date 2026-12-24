"""Stand-ins for agents that are not built yet. Each does the safe thing: the call is handed off.

They read nothing, push nothing and approve nothing. A run says which were used. Conversation is
replaced by VOI-13 and VOI-14, Identity by VOI-15 and the Critic by VOI-10.
"""

from deskagent.contracts import (
    CallEnding,
    CallFacts,
    CallOpening,
    CloseTurn,
    CriticCode,
    CriticVerdict,
    Goal,
    GoalEnd,
    GoalResult,
    IdentityResult,
    ReviewRequest,
    Verification,
)
from deskagent.ports import AgentPorts

_PASSED_ON = "I have passed this to the support team, who will follow up. Goodbye."
_NOT_PASSED_ON = "I could not finish this. Please continue in the employee support app. Goodbye."


class StandInConversation:
    """Understands nothing, so it finds no need."""

    def __init__(self, ports: AgentPorts) -> None:
        self._line = ports.line

    async def open(self, opening: CallOpening) -> CallFacts:
        return CallFacts(
            call_id=opening.call_id,
            revision=1,
            channel=opening.channel,
            started_at=opening.started_at,
        )

    async def pursue(self, goal: Goal, facts: CallFacts) -> GoalResult:
        return GoalResult(end=GoalEnd.GAVE_UP, facts=facts)

    async def finish(self, ending: CallEnding, facts: CallFacts) -> None:
        await self._line.say(CloseTurn(say=_PASSED_ON if ending.handed_off else _NOT_PASSED_ON))


class StandInIdentity:
    async def identify(self, facts: CallFacts) -> IdentityResult:
        return IdentityResult(verification=Verification.NOT_VERIFIED, attempts=0)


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
