"""Scripted agents for tests of the call flow. None of these is ever used by the app."""

from collections.abc import Callable, Sequence
from datetime import datetime

from deskagent.contracts import (
    ActionTarget,
    Agent,
    AgreeToWrite,
    CallEnding,
    CallFacts,
    CallId,
    CallOpening,
    CaseType,
    CloseTurn,
    ConfirmableWrite,
    ConfirmActionTurn,
    Confirmation,
    CriticCode,
    CriticVerdict,
    Decision,
    DetailWanted,
    EmployeeId,
    Goal,
    GoalEnd,
    GoalResult,
    HandedOff,
    HandOff,
    HandoffReason,
    IdentityResult,
    NeedMore,
    NoteAction,
    Outcome,
    PolicyId,
    Proceed,
    QueueId,
    Rebuild,
    Receipt,
    RedactedText,
    ResolutionStep,
    ReviewRequest,
    RuleRef,
    Slot,
    TicketRef,
    TriageRequest,
    Verification,
    WriteKind,
    WriteProposal,
    Written,
)
from deskagent.contracts.heard import HeardReply, HeardSpeech
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import AgentPorts, TicketAgent
from support.world import ANA

STARTED = datetime(2026, 9, 3, 13, 4)

Answer = Written | Rebuild | HandedOff
Step = GoalResult | Exception | Callable[[Goal, CallFacts], GoalResult]


def the_facts(*needs: dict[str, object], revision: int = 1, **more: object) -> CallFacts:
    listed = needs or ({},)
    return CallFacts.model_validate(
        {
            "call_id": CallId("CALL-APP"),
            "revision": revision,
            "channel": "app",
            "started_at": STARTED,
            "needs": [
                {"number": number, "statement": "needs help", **need}
                for number, need in enumerate(listed, start=1)
            ],
            **more,
        }
    )


def detail(value: object, status: str = "confirmed") -> dict[str, object]:
    return {"value": value, "status": status, "turn": 1}


def said_yes(reply: HeardReply) -> bool:
    """Enough for a scripted caller. VOI-14 decides what really counts as a yes."""
    return any(
        isinstance(event, HeardSpeech) and event.nbest[0].text.startswith(("yes", "sure"))
        for event in reply.events
    )


class ScriptedConversation:
    """Returns the facts and the goal results a test lists.

    Agreeing to a write really asks through the line, because the gateway takes a yes only for a
    question it saw.
    """

    def __init__(
        self, ports: AgentPorts, facts: CallFacts, steps: Sequence[Step | None] = ()
    ) -> None:
        self._ports = ports
        self._facts = facts
        self._steps = list(steps)
        self.goals: list[Goal] = []
        self.replies: list[HeardReply] = []  # to questions about a write
        self.ending: CallEnding | None = None

    async def open(self, opening: CallOpening) -> CallFacts:
        return self._facts

    async def pursue(self, goal: Goal, facts: CallFacts) -> GoalResult:
        self.goals.append(goal)
        step = self._steps.pop(0) if self._steps else None
        if step is not None:  # None asks as usual
            if isinstance(step, Exception):
                raise step
            return step if isinstance(step, GoalResult) else step(goal, facts)
        if isinstance(goal, AgreeToWrite):
            return await self.ask(goal, facts)
        return GoalResult(end=GoalEnd.GAVE_UP, facts=facts)

    async def ask(self, goal: AgreeToWrite, facts: CallFacts) -> GoalResult:
        target = ActionTarget(action=goal.action.confirm_action, target=goal.action.target)
        turn = ConfirmActionTurn(say="Shall I do that?", value=target)
        reply = await self._ports.line.say(turn, about=goal.action)
        self.replies.append(reply)
        agreed = said_yes(reply)
        return GoalResult(
            end=GoalEnd.REACHED if agreed else GoalEnd.DECLINED,
            facts=facts,
            confirmation=Confirmation(
                action_fingerprint=goal.action.fingerprint,
                facts_revision=facts.revision,
                agreed=agreed,
                turn=reply.turn,
            ),
        )

    async def finish(self, ending: CallEnding, facts: CallFacts) -> None:
        self.ending = ending
        await self._ports.line.say(CloseTurn(say="Thank you for calling. Goodbye."))


class ScriptedIdentity:
    def __init__(self, result: IdentityResult | Exception) -> None:
        self._result = result
        self.asked = 0

    async def identify(self, facts: CallFacts) -> IdentityResult:
        self.asked += 1
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


class ScriptedTriage:
    """Answers with the decisions listed, brought up to the revision it was asked about."""

    def __init__(
        self, *decisions: Decision | Exception, urgent_at: dict[int, HandOff] | None = None
    ) -> None:
        self._decisions = list(decisions)
        self._urgent_at = urgent_at or {}
        self.requests: list[TriageRequest] = []
        self.screened: list[int] = []

    async def urgent(self, facts: CallFacts) -> HandOff | None:
        self.screened.append(facts.revision)
        return self._urgent_at.get(facts.revision)

    async def decide(self, request: TriageRequest) -> Decision:
        self.requests.append(request)
        # The last decision repeats, as a real one would when nothing has changed.
        last = len(self._decisions) == 1
        decision = self._decisions[0] if last else self._decisions.pop(0)
        if isinstance(decision, Exception):
            raise decision
        marks = {"need_number": request.need_number, "facts_revision": request.facts.revision}
        return decision.model_copy(update=marks)


class ScriptedCritic:
    """Approves unless told otherwise, and records its verdict as the real one must."""

    def __init__(self, ports: AgentPorts, *refusals: tuple[CriticCode, ...] | Exception) -> None:
        self._ports = ports
        self._refusals = list(refusals)
        self.reviewed: list[ReviewRequest] = []

    async def review(self, request: ReviewRequest) -> CriticVerdict:
        self.reviewed.append(request)
        codes = self._refusals.pop(0) if self._refusals else ()
        if isinstance(codes, Exception):
            raise codes
        verdict = CriticVerdict(
            proposal_fingerprint=request.proposal.fingerprint, approved=not codes, codes=codes
        )
        await self._ports.approvals.critic_answered(request.proposal, verdict)
        return verdict


class ScriptedTicket:
    """Answers each send as a test lists, for what the real Ticket cannot do yet."""

    def __init__(self, real: TicketAgent, *answers: Answer) -> None:
        self._real = real
        self._answers = list(answers)

    def propose(
        self,
        decision: Proceed,
        facts: CallFacts,
        refused_for: tuple[CriticCode, ...] = (),
        steps: tuple[ResolutionStep, ...] = (),
    ) -> WriteProposal | None:
        return self._real.propose(decision, facts, refused_for, steps)

    async def send(self, facts: CallFacts, proposal: WriteProposal) -> Answer:
        return self._answers.pop(0)

    async def hand_off(self, decision: HandOff, summary: RedactedText | None = None) -> HandedOff:
        return await self._real.hand_off(decision, summary)


class ScriptedTeam:
    """Makes agents with a function, so a test can swap any of them."""

    stand_ins: frozenset[Agent] = frozenset()

    def __init__(self, make: Callable[[CallSetup], CallAgents]) -> None:
        self._make = make
        self.made: dict[CallId, CallAgents] = {}

    def for_call(self, setup: CallSetup) -> CallAgents:
        agents = self._make(setup)
        self.made[setup.call_id] = agents
        return agents


SIGNED_IN = IdentityResult(
    verification=Verification.VERIFIED_SESSION, employee_id=EmployeeId(ANA), attempts=0
)


RULE = RuleRef(rule_id="R-1", policy_id=PolicyId("DESK-X"), section="1", section_hash="abc")
FOLLOW_UP = QueueId("Q-APP-FOLLOWUP")
NOTE = NoteAction(ticket_ref=TicketRef("IT-1001"))


def proceed(write: ConfirmableWrite | None = NOTE, **more: object) -> Proceed:
    return Proceed.model_validate(
        {
            "need_number": 1,
            "facts_revision": 1,
            "outcome": Outcome.UPDATE_EXISTING if write else Outcome.STATUS_ONLY,
            "case_type": CaseType.STATUS_FOLLOWUP,
            "write": write,
            "next_owner": "GRP-ACCESS",
            "reference": "IT-1001",
            "service_id": "RES-1",
            "rules": (RULE,),
            **more,
        }
    )


def handoff(
    reason: HandoffReason = HandoffReason.CANNOT_DECIDE,
    queue: QueueId = FOLLOW_UP,
    outcome: Outcome = Outcome.SECURE_HANDOFF,
    case_type: CaseType = CaseType.STATUS_FOLLOWUP,
) -> HandOff:
    return HandOff(
        need_number=1,
        facts_revision=1,
        outcome=outcome,
        case_type=case_type,
        queue=queue,
        reason=reason,
    )


def compromise() -> HandOff:
    return handoff(
        HandoffReason.SUSPECTED_COMPROMISE,
        QueueId("Q-SECOPS"),
        Outcome.SECURITY_ESCALATION,
        CaseType.SECURITY,
    )


def reset() -> HandOff:
    return handoff(
        HandoffReason.CREDENTIAL_RESET,
        QueueId("Q-IDENTITY-RECOVERY"),
        Outcome.SECURE_HANDOFF,
        CaseType.SECURITY,
    )


def wants(slot: Slot) -> NeedMore:
    return NeedMore(need_number=1, facts_revision=1, wanted=DetailWanted(slot=slot))


def receipt(reference: str, kind: WriteKind = WriteKind.NOTE) -> Receipt:
    return Receipt(
        call_id=CallId("CALL-APP"), kind=kind, reference=reference, action_fingerprint="f"
    )


def written(reference: str) -> Written:
    return Written(receipt=receipt("NOTE-1"), reference=TicketRef(reference))


def handed_off(confirmed: bool = True, queue: QueueId = FOLLOW_UP) -> HandedOff:
    return HandedOff(
        queue=queue,
        reason=HandoffReason.CANNOT_DECIDE,
        receipt=receipt("HO-1", WriteKind.HANDOFF) if confirmed else None,
    )
