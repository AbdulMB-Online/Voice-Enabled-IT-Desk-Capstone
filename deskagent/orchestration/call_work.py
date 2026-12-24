"""Works through the needs of one call: the order of the agents, and the two loops.

The first loop goes back to Triage whenever something was learned or changed. The second goes
back once when the Critic refuses a write. No policy is decided here.
"""

from dataclasses import dataclass, field

from deskagent.contracts import (
    Agent,
    AgreeToWrite,
    AttemptResult,
    CallFacts,
    CallId,
    CaseType,
    CriticCode,
    CriticReviewStep,
    Decision,
    DecisionStep,
    Detail,
    DetailStatus,
    DetailWanted,
    EmployeeNumber,
    GetDetail,
    Goal,
    GoalEnd,
    GoalResult,
    HandedOff,
    HandOff,
    HandoffReason,
    IdentityResult,
    InstructStep,
    Need,
    NeedMore,
    Outcome,
    Proceed,
    QueueId,
    Rebuild,
    ReviewRequest,
    Slot,
    StepKind,
    StepResult,
    StepTried,
    TriageRequest,
    TryStep,
    Unresolved,
    Verification,
    VerifyStep,
    WriteKind,
    WriteProposal,
    WriteStep,
    Written,
)
from deskagent.contracts.goals import SLOTS_OF_THE_CALL
from deskagent.domain.call.changes import detail_steps
from deskagent.domain.call.progress import question_of
from deskagent.domain.call.report import NeedResult, from_handoff, from_proceed
from deskagent.graph.overlay import CallOverlay
from deskagent.orchestration.handoffs import Handoffs
from deskagent.orchestration.limits import CallBudget, LimitedLine
from deskagent.orchestration.step_log import StepLog
from deskagent.orchestration.team import CallAgents
from deskagent.ports import (
    AgentPorts,
    CallNotActive,
    IdentityUnavailable,
    ModelRefused,
    ModelUnavailable,
    PortError,
    ReplyDidNotFit,
    StoreUnavailable,
    TransportFailure,
    UnexpectedReply,
    WriteOutcomeUnknown,
)

_REFUSALS_ALLOWED = 1  # by the Critic, on the whole call. The next one hands off
_USABLE = frozenset({DetailStatus.CONFIRMED, DetailStatus.KEYED})
_GONE = frozenset({GoalEnd.SILENT, GoalEnd.HUNG_UP})
_DEPENDENCY = (
    IdentityUnavailable,
    ModelRefused,
    ModelUnavailable,
    ReplyDidNotFit,
    StoreUnavailable,
    TransportFailure,
    UnexpectedReply,
    WriteOutcomeUnknown,
)


class CallCannotGoOn(Exception):
    """Every need still open is handed off for this reason."""

    def __init__(self, reason: HandoffReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


class UnusableAnswer(Exception):
    """An agent answered with something that does not fit what it was asked."""


def reason_for(error: PortError) -> HandoffReason:
    down = isinstance(error, _DEPENDENCY)
    return HandoffReason.DEPENDENCY_DOWN if down else HandoffReason.CANNOT_DECIDE


@dataclass
class OpenCall:
    """What the orchestrator holds about a call while it is under way."""

    call_id: CallId
    ports: AgentPorts  # the orchestrator's own
    line: LimitedLine
    budget: CallBudget
    overlay: CallOverlay
    log: StepLog
    handoffs: Handoffs
    follow_up: QueueId
    tries_per_detail: int
    identity: IdentityResult | None = None
    facts: CallFacts | None = None
    results: list[NeedResult] = field(default_factory=list)

    async def give_up(
        self, reason: HandoffReason, case_type: CaseType = CaseType.SERVICE_REQUEST
    ) -> None:
        """Does not need any agent to be working."""
        sent = await self.handoffs.direct(self.follow_up, reason)
        security = reason is HandoffReason.SUSPECTED_COMPROMISE
        self.results.append(
            NeedResult(
                outcome=Outcome.SECURE_HANDOFF,
                case_type=CaseType.SECURITY if security else case_type,
                compromise=security,
                next_owner=sent.queue if sent.confirmed else "",
            )
        )

    async def identified(self, identity: IdentityResult) -> None:
        self.identity = identity
        step = VerifyStep(kind=StepKind.VERIFY, verification=identity.verification)
        await self.log.add(Agent.IDENTITY, step)


@dataclass
class _NeedProgress:
    """What was learned about one need. All but the steps tried belongs to one set of facts."""

    declined: bool = False
    refused_for: tuple[CriticCode, ...] = ()
    unresolved: Unresolved | None = None
    tried: tuple[StepTried, ...] = ()
    case_type: CaseType = CaseType.SERVICE_REQUEST

    def facts_changed(self) -> None:
        self.declined = False
        self.refused_for = ()
        self.unresolved = None


class CallWork:
    def __init__(self, call: OpenCall, agents: CallAgents, facts: CallFacts) -> None:
        self._call = call
        self._agents = agents
        self._facts = facts
        self._progress: dict[int, _NeedProgress] = {}
        self._settled: set[int] = set()
        self._screened: int | None = None  # the revision last checked for a compromise
        self._concern = False
        self._agreed: tuple[str, int] | None = None  # the action, and the facts it was agreed on
        self._declined: set[str] = set()  # actions
        self._refused: set[str] = set()  # proposals
        self._refusals = 0
        self._written: dict[str, Written] = {}  # by action

    async def run(self) -> None:
        """Returns once every need is settled, or a compromise has ended the call."""
        await self._record(None)
        while not await self._compromised():
            need = next((n for n in self._facts.needs if n.number not in self._settled), None)
            if need is None:
                return
            if self._call.line.ended:
                raise CallCannotGoOn(HandoffReason.NO_RESPONSE)
            await self._try_to_settle(need)

    async def _try_to_settle(self, need: Need) -> None:
        """A failure costs the caller this need, not the ones after it."""
        try:
            await self._one_round(need)
        except CallNotActive:
            raise CallCannotGoOn(HandoffReason.NO_RESPONSE) from None
        except PortError as error:
            await self._give_up_on(need, reason_for(error))
        except UnusableAnswer:
            await self._give_up_on(need, HandoffReason.CANNOT_DECIDE)

    async def _one_round(self, need: Need) -> None:
        """One question to Triage, and what follows from its answer."""
        decision = await self._decide(need)
        if isinstance(decision, HandOff):
            await self._hand_off(need, decision)
        elif isinstance(decision, NeedMore):
            await self._get(need, decision)
        else:
            await self._proceed(need, decision)

    # Asking Triage

    async def _compromised(self) -> bool:
        """Checked once for each set of facts, before anything else is done with them."""
        if self._screened == self._facts.revision and not self._concern:
            return False
        self._call.budget.step()
        decision = await self._agents.triage.urgent(self._facts)
        self._screened = self._facts.revision
        if decision is not None:
            await self._hand_off(None, decision)
            return True
        if self._concern:
            # Conversation heard something that Triage cannot place, so nothing more is done.
            raise CallCannotGoOn(HandoffReason.SUSPECTED_COMPROMISE)
        return False

    async def _decide(self, need: Need) -> Decision:
        progress = self._progress_of(need)
        request = TriageRequest(
            facts=self._facts,
            need_number=need.number,
            identity=self._call.identity,
            declined=progress.declined,
            tried=progress.tried,
            refused_for=progress.refused_for,
            unresolved=progress.unresolved,
        )
        self._call.budget.asked(question_of(request))
        self._call.budget.step()
        decision = await self._agents.triage.decide(request)
        if (decision.need_number, decision.facts_revision) != (need.number, self._facts.revision):
            raise UnusableAnswer
        if not isinstance(decision, NeedMore):
            progress.case_type = decision.case_type
            await self._call.log.add(
                Agent.TRIAGE,
                DecisionStep(
                    kind=StepKind.DECISION,
                    outcome=decision.outcome,
                    rule_ids=tuple(rule.rule_id for rule in decision.rules),
                ),
                evidence=tuple(dict.fromkeys(rule.policy_id for rule in decision.rules)),
            )
        return decision

    def _progress_of(self, need: Need) -> _NeedProgress:
        return self._progress.setdefault(need.number, _NeedProgress())

    # Getting what Triage asked for

    async def _get(self, need: Need, decision: NeedMore) -> None:
        wanted = decision.wanted
        if not isinstance(wanted, DetailWanted):
            await self._try_step(
                need,
                TryStep(need_number=need.number, article_id=wanted.article_id, step=wanted.step),
            )
        elif wanted.slot is Slot.EMPLOYEE_ID:
            await self._identify(need)
        else:
            of_the_call = wanted.slot in SLOTS_OF_THE_CALL
            await self._ask_for(need, wanted.slot, None if of_the_call else need.number)

    async def _ask_for(self, need: Need, slot: Slot, need_number: int | None) -> None:
        tries = self._call.tries_per_detail
        result = await self._pursue(GetDetail(slot=slot, need_number=need_number, tries=tries))
        if result.end is GoalEnd.UNRESOLVED:
            self._progress_of(need).unresolved = result.unresolved
        elif result.end is GoalEnd.GAVE_UP and slot is Slot.EMPLOYEE_ID:
            # Triage decides what can still be done for a caller nobody could verify.
            await self._call.identified(
                IdentityResult(verification=Verification.NOT_VERIFIED, attempts=0)
            )
        elif result.end is GoalEnd.GAVE_UP:
            await self._give_up_on(need, HandoffReason.CANNOT_DECIDE)

    async def _identify(self, need: Need) -> None:
        """Identity is asked once. It makes its own second attempt when the policy allows one."""
        if self._call.identity is not None:
            raise UnusableAnswer
        number: Detail[EmployeeNumber] | None = self._facts.employee_number
        if number is None or number.status not in _USABLE:
            await self._ask_for(need, Slot.EMPLOYEE_ID, None)
            return
        self._call.budget.step()
        try:
            identity = await self._agents.identity.identify(self._facts)
        except PortError:
            # A push may have gone out, so no later need may cause another one.
            self._call.identity = IdentityResult(verification=Verification.UNAVAILABLE, attempts=0)
            raise
        await self._call.identified(identity)

    async def _try_step(self, need: Need, goal: TryStep) -> None:
        result = await self._pursue(goal)
        if result.end is GoalEnd.GAVE_UP:
            await self._give_up_on(need, HandoffReason.CANNOT_DECIDE)
        if result.attempt is None:
            return
        progress = self._progress_of(need)
        progress.tried += (
            StepTried(article_id=goal.article_id, step=goal.step, result=result.attempt),
        )
        answered = result.attempt is not AttemptResult.NO_ANSWER
        await self._call.log.add(
            Agent.CONVERSATION,
            InstructStep(
                kind=StepKind.INSTRUCT,
                article_id=goal.article_id,
                step=goal.step,
                test=result.attempt,
            ),
            evidence=(goal.article_id,),
            result=StepResult.OK if answered else StepResult.UNKNOWN,
        )

    async def _pursue(self, goal: Goal) -> GoalResult:
        """The new facts are recorded first, which cancels anything decided on the old ones."""
        self._call.budget.step()
        result = await self._agents.conversation.pursue(goal, self._facts)
        if result.facts != self._facts:
            before, self._facts = self._facts, result.facts
            await self._record(before)
            for progress in self._progress.values():
                progress.facts_changed()
        if result.end in _GONE:
            raise CallCannotGoOn(HandoffReason.NO_RESPONSE)
        self._concern = self._concern or result.end is GoalEnd.SECURITY_CONCERN
        return result

    async def _record(self, before: CallFacts | None) -> None:
        self._call.facts = self._facts
        await self._call.ports.approvals.facts_are(self._facts)
        for step in detail_steps(before, self._facts):
            await self._call.log.add(Agent.CONVERSATION, step)

    # Writing

    async def _proceed(self, need: Need, decision: Proceed) -> None:
        if decision.write is None:
            self._settle(need, from_proceed(decision, need, None))
            return
        if self._call.identity is None or self._call.identity.employee_id is None:
            raise UnusableAnswer
        action = decision.write.fingerprint
        if action in self._written:
            self._settle(need, from_proceed(decision, need, self._written[action]))
        elif action in self._declined:
            await self._already_declined(need)
        elif self._agreed == (action, self._facts.revision) or await self._agree(need, decision):
            await self._review_and_send(need, decision)

    async def _already_declined(self, need: Need) -> None:
        """Triage is told of the no once. If it still wants the write, a person takes over."""
        progress = self._progress_of(need)
        if progress.declined:
            await self._give_up_on(need, HandoffReason.CANNOT_DECIDE)
        progress.declined = True

    async def _agree(self, need: Need, decision: Proceed) -> bool:
        """True only for a yes to this exact write, on the facts it was decided from."""
        if decision.write is None:
            raise UnusableAnswer
        asked_on = self._facts.revision
        goal = AgreeToWrite(need_number=need.number, action=decision.write)
        result = await self._pursue(goal)
        if result.end is GoalEnd.GAVE_UP:
            await self._give_up_on(need, HandoffReason.CANNOT_DECIDE)
            return False
        answer, unchanged = result.confirmation, self._facts.revision == asked_on
        if answer is None:
            return False
        if not answer.agreed:
            self._declined.add(decision.write.fingerprint)
            self._progress_of(need).declined = unchanged
            await self._call.ports.approvals.caller_answered(answer)
            return False
        if not unchanged:
            return False
        await self._call.ports.approvals.caller_answered(answer)
        self._agreed = (decision.write.fingerprint, asked_on)
        return True

    async def _review_and_send(self, need: Need, decision: Proceed) -> None:
        refused_for = self._progress_of(need).refused_for
        proposal = self._agents.ticket.propose(decision, self._facts, refused_for)
        if proposal is None or proposal.action != decision.write:
            raise UnusableAnswer
        sent = await self._send_if_approved(need, decision, proposal)
        if isinstance(sent, Rebuild):  # plainer words for the same write, so a new review
            sent = await self._send_if_approved(need, decision, sent.proposal)
        if isinstance(sent, Rebuild):
            raise UnusableAnswer
        if isinstance(sent, Written):
            await self._write_done(need, decision, sent)
        elif isinstance(sent, HandedOff):
            kept = await self._call.handoffs.made(sent)
            self._settle(need, _handed_over(kept, decision.case_type))

    async def _send_if_approved(
        self, need: Need, decision: Proceed, proposal: WriteProposal
    ) -> Written | Rebuild | HandedOff | None:
        """None when the Critic refused."""
        if not await self._approved(need, decision, proposal):
            return None
        self._call.budget.step()
        try:
            return await self._agents.ticket.send(self._facts, proposal)
        finally:
            self._call.overlay.records_changed()

    async def _approved(self, need: Need, decision: Proceed, proposal: WriteProposal) -> bool:
        if proposal.fingerprint in self._refused:
            await self._give_up_on(need, HandoffReason.CRITIC_REFUSED)
            return False
        self._call.budget.step()
        verdict = await self._agents.critic.review(
            ReviewRequest(
                proposal=proposal,
                decision=decision,
                facts=self._facts,
                steps=self._call.log.steps,
            )
        )
        if verdict.proposal_fingerprint != proposal.fingerprint:
            raise UnusableAnswer
        await self._call.log.add(
            Agent.CRITIC,
            CriticReviewStep(
                kind=StepKind.CRITIC_REVIEW, approved=verdict.approved, codes=verdict.codes
            ),
        )
        if verdict.approved:
            return True
        self._refused.add(proposal.fingerprint)
        self._refusals += 1
        self._progress_of(need).refused_for = verdict.codes
        if self._refusals > _REFUSALS_ALLOWED:
            await self._give_up_on(need, HandoffReason.CRITIC_REFUSED)
        return False

    async def _write_done(self, need: Need, decision: Proceed, sent: Written) -> None:
        self._written[sent.receipt.action_fingerprint] = sent
        kind = WriteKind(sent.receipt.kind)
        await self._call.log.add(
            Agent.TICKET, WriteStep(kind=StepKind.WRITE, write=kind, reference=sent.reference)
        )
        self._settle(need, from_proceed(decision, need, sent))

    # Settling a need

    def _settle(self, need: Need | None, result: NeedResult) -> None:
        self._call.results.append(result)
        if need is not None:
            self._settled.add(need.number)

    async def _hand_off(self, need: Need | None, decision: HandOff) -> None:
        sent = await self._call.handoffs.through(self._agents.ticket, decision)
        self._settle(need, from_handoff(decision, sent))
        if decision.outcome is Outcome.SECURITY_ESCALATION:
            self._settled.update(n.number for n in self._facts.needs)

    async def _give_up_on(self, need: Need, reason: HandoffReason) -> None:
        await self._call.give_up(reason, self._progress_of(need).case_type)
        self._settled.add(need.number)


def _handed_over(sent: HandedOff, case_type: CaseType) -> NeedResult:
    """Ticket could not finish the write, and passed the need on instead."""
    return NeedResult(
        outcome=Outcome.SECURE_HANDOFF,
        case_type=case_type,
        next_owner=sent.queue if sent.confirmed else "",
    )
