"""Works through the needs of one call: the order of the agents, and the two loops.

The first loop goes back to Triage whenever something was learned or changed. The second goes
back once when the Critic refuses a write, unless it suspects a compromise, which goes straight
to security. No policy is decided here.
"""

from dataclasses import dataclass, field, replace

from deskagent.contracts import (
    HANDOFF_OUTCOMES,
    Agent,
    AgreeToWrite,
    AttemptResult,
    BlockReason,
    CallFacts,
    CallId,
    CaseType,
    ConfirmableWrite,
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
    RedactedText,
    ResolutionStep,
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
from deskagent.domain.call.changes import corrected_needs, detail_steps
from deskagent.domain.call.deadline_offer import offers_a_deadline
from deskagent.domain.call.progress import question_of
from deskagent.domain.call.report import (
    NeedResult,
    confirmed_deadline,
    from_handoff,
    from_proceed,
    handed_over,
    is_compromise,
)
from deskagent.domain.conversation.filling import (
    cleared,
    detail_of,
    in_doubt,
    put_back,
    revised,
)
from deskagent.domain.critic.codes import ABOUT_THE_TEXT
from deskagent.domain.ticket.text import Background, handoff_detail
from deskagent.graph.overlay import CallOverlay
from deskagent.guardrails.handoff_texts import HANDOFF_TEXTS
from deskagent.orchestration.handoffs import Handoffs
from deskagent.orchestration.limits import CallBudget, LimitedLine
from deskagent.orchestration.step_log import StepLog
from deskagent.orchestration.team import CallAgents
from deskagent.ports import (
    AgentPorts,
    AuthorityNotChecked,
    Blocked,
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
    AuthorityNotChecked,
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
    down = isinstance(error, _DEPENDENCY) or (
        isinstance(error, Blocked) and error.reason is BlockReason.CANNOT_KEEP_RECORDS
    )
    return HandoffReason.DEPENDENCY_DOWN if down else HandoffReason.CANNOT_DECIDE


def _caller_spoke(error: PortError) -> bool:
    return isinstance(error, Blocked) and error.reason is BlockReason.CALLER_SPOKE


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
    security: QueueId
    tries_per_detail: int
    offer_deadline: bool = False
    identity: IdentityResult | None = None
    facts: CallFacts | None = None
    # A compromise is suspected and nobody has taken it yet. However the call ends, security
    # is told.
    concern: bool = False
    case_types: dict[int, CaseType] = field(default_factory=dict)  # as Triage last saw each need
    by_need: dict[int, NeedResult] = field(default_factory=dict)
    of_the_call: list[NeedResult] = field(default_factory=list)  # tied to no one need
    # Where the steps tried for each need are in the step log.
    logged: dict[int, frozenset[int]] = field(default_factory=dict)

    def steps_for(self, number: int | None) -> tuple[ResolutionStep, ...]:
        """The log without what was tried for other needs, which may be from the same article."""
        mine = self.logged.get(number, frozenset()) if number is not None else frozenset()
        return tuple(
            step
            for step in self.log.steps
            if step.detail.kind is not StepKind.INSTRUCT or step.seq in mine
        )

    @property
    def results(self) -> tuple[tuple[int | None, NeedResult], ...]:
        """In the order the needs were raised, then what belongs to the call as a whole."""
        needs = [(number, self._latest(number, r)) for number, r in sorted(self.by_need.items())]
        return (*needs, *((None, self._with_owner(result)) for result in self.of_the_call))

    def _latest(self, number: int, result: NeedResult) -> NeedResult:
        """With the deadline as it now stands, because the caller may have changed it since."""
        needs = self.facts.needs if self.facts is not None else ()
        need = next((n for n in needs if n.number == number), None)
        if need is None or result.outcome in HANDOFF_OUTCOMES:
            return self._with_owner(result)
        return replace(result, deadline=confirmed_deadline(need))

    def _with_owner(self, result: NeedResult) -> NeedResult:
        """A later need may have got through to a queue that this one did not."""
        if result.next_owner or not self.handoffs.confirmed(QueueId(result.handed_to)):
            return result
        return replace(result, next_owner=result.handed_to)

    def handoff_text(self, reason: HandoffReason, numbers: tuple[int, ...]) -> RedactedText | None:
        """The fixed sentence with what was established, or None to send it alone. The gateway
        screens it, and sends the fixed one if it cannot go."""
        needs = self.facts.needs if self.facts is not None else ()
        parts = [
            Background(need=need, steps=self.steps_for(need.number), others=needs)
            for need in needs
            if need.number in numbers
        ]
        added = handoff_detail(reason, parts)
        return RedactedText(f"{HANDOFF_TEXTS[reason]}{added}") if added else None

    async def give_up(self, reason: HandoffReason, need_number: int | None = None) -> None:
        """Hands off one need, or everything still open. No agent has to be working."""
        if reason is HandoffReason.SUSPECTED_COMPROMISE:
            sent = await self.handoffs.direct(self.security, reason, CaseType.SECURITY)
            self.of_the_call.append(
                handed_over(sent, reason, CaseType.SECURITY, Outcome.SECURITY_ESCALATION)
            )
            return
        numbers = self.still_open() if need_number is None else (need_number,)
        case_type = self._case_type(numbers[0]) if numbers else CaseType.SERVICE_REQUEST
        summary = self.handoff_text(reason, numbers)
        unsent = summary is not None and self.handoffs.holds(self.follow_up)
        sent = await self.handoffs.direct(self.follow_up, reason, case_type, summary)
        for number in numbers:
            result = handed_over(sent, reason, self._case_type(number))
            self.by_need[number] = replace(result, unsent=unsent)
        if not self.results:  # nothing the caller said became a need
            self.of_the_call.append(handed_over(sent, reason, CaseType.SERVICE_REQUEST))

    def still_open(self) -> tuple[int, ...]:
        needs = self.facts.needs if self.facts is not None else ()
        return tuple(need.number for need in needs if need.number not in self.by_need)

    def _case_type(self, number: int) -> CaseType:
        return self.case_types.get(number, CaseType.SERVICE_REQUEST)

    async def identified(self, identity: IdentityResult) -> None:
        self.identity = identity
        step = VerifyStep(kind=StepKind.VERIFY, verification=identity.verification)
        await self.log.add(Agent.IDENTITY, step)


@dataclass
class _NeedProgress:
    """What was learned about one need. Steps tried and laptop words outlast a change of facts."""

    declined: bool = False
    refused_for: tuple[CriticCode, ...] = ()
    unresolved: Unresolved | None = None
    tried: tuple[StepTried, ...] = ()
    offered_deadline: bool = False  # asked once for a need, whatever changes afterwards

    def facts_changed(self) -> None:
        self.declined = False
        self.refused_for = ()
        if self.unresolved is not None and self.unresolved.slot is not Slot.DEVICE:
            self.unresolved = None  # which laptop it is does not change with the other facts


class CallWork:
    def __init__(self, call: OpenCall, agents: CallAgents, facts: CallFacts) -> None:
        self._call = call
        self._agents = agents
        self._facts = facts
        self._progress: dict[int, _NeedProgress] = {}
        self._corrected: set[int] = set()  # written, and then changed by the caller
        self._over = False  # security has the call, so nothing more is done
        self._screened: int | None = None  # the revision last checked for a compromise
        self._agreed: tuple[str, int] | None = None  # the action, and the facts it was agreed on
        self._declined: set[str] = set()  # actions
        self._refused: set[str] = set()  # proposals
        self._refusals = 0
        self._written: dict[str, Written] = {}  # by action

    async def run(self) -> None:
        """Returns once every need is settled, or a compromise has ended the call."""
        await self._record(None, self._facts)
        while not self._over and not await self._compromised():
            need = next((n for n in self._facts.needs if self._is_open(n.number)), None)
            if need is None:
                return
            if self._call.line.ended:
                raise CallCannotGoOn(HandoffReason.NO_RESPONSE)
            await self._try_to_settle(need)

    def _is_open(self, number: int) -> bool:
        return number not in self._call.by_need or number in self._corrected

    async def _try_to_settle(self, need: Need) -> None:
        """A failure costs the caller this need, not the ones after it. A concern about a
        compromise outlives any failure, and is looked at before anything else is done."""
        try:
            await self._one_round(need)
        except CallNotActive:
            raise CallCannotGoOn(HandoffReason.NO_RESPONSE) from None
        except PortError as error:
            await self._failed(need, reason_for(error))
        except UnusableAnswer:
            await self._failed(need, HandoffReason.CANNOT_DECIDE)

    async def _failed(self, need: Need, reason: HandoffReason) -> None:
        if not self._call.concern:
            await self._give_up_on(need, reason)

    async def _one_round(self, need: Need) -> None:
        """One question to Triage, and what follows from its answer."""
        settled = self._call.by_need.get(need.number)
        if settled is not None and settled.wrote:
            await self._pass_on(need, settled)
            return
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
        if self._screened == self._facts.revision and not self._call.concern:
            return False
        self._call.budget.step()
        decision = await self._agents.triage.urgent(self._facts)
        self._screened = self._facts.revision
        if decision is not None:
            await self._hand_off(None, decision)
            return True
        if self._call.concern:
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
        lost_before = self._call.log.lost
        decision = await self._agents.triage.decide(request)
        if (decision.need_number, decision.facts_revision) != (need.number, self._facts.revision):
            raise UnusableAnswer
        if decision.case_type is not None:
            self._call.case_types[need.number] = decision.case_type
        if not isinstance(decision, NeedMore):
            await self._call.log.add(
                Agent.TRIAGE,
                DecisionStep(
                    kind=StepKind.DECISION,
                    outcome=decision.outcome,
                    rule_ids=tuple(rule.rule_id for rule in decision.rules),
                ),
                evidence=tuple(dict.fromkeys(rule.policy_id for rule in decision.rules)),
            )
        if not isinstance(decision, HandOff):
            self._require_history(lost_before)
        return decision

    def _require_history(self, lost_before: int) -> None:
        """The gateway checks before each private read. The records can go down after it, so a
        decision that may rest on one is not used unless the desk could keep a history of both."""
        overlay = self._call.overlay
        kept = overlay.keeping and self._call.log.lost == lost_before
        if overlay.read_private and not kept:
            raise Blocked(BlockReason.CANNOT_KEEP_RECORDS)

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
        elif wanted.slot is Slot.SYMPTOM and need.symptom is not None:
            await self._ask_what_goes_wrong(need.number, need.symptom)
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

    async def _ask_what_goes_wrong(self, number: int, held: Detail[RedactedText]) -> None:
        """Triage holds a symptom and asks for one, so what was said tells it too little.

        A symptom is never read back, and Conversation takes one it holds as the answer. So it
        is put aside and the caller is asked once. With nothing better, what they first said
        stands, and nobody is handed off for having no more to say.
        """
        before = self._facts
        aside = cleared(before, Slot.SYMPTOM, need_number=number)
        await self._record(before, revised(before, aside))
        await self._pursue(GetDetail(slot=Slot.SYMPTOM, need_number=number, tries=1))
        now = self._facts
        if detail_of(now, Slot.SYMPTOM, need_number=number) is None:
            back = put_back(now, Slot.SYMPTOM, held, need_number=number)
            await self._record(now, revised(now, back))

    async def _identify(self, need: Need) -> None:
        """Identity is asked once. It makes its own second attempt when the policy allows one.

        It is asked again only if the caller spoke before a push could leave. Their number is then
        read back again, and what they said is the first thing heard.
        """
        if self._call.identity is not None:
            raise UnusableAnswer
        number: Detail[EmployeeNumber] | None = self._facts.employee_number
        if number is None or number.status not in _USABLE:
            await self._ask_for(need, Slot.EMPLOYEE_ID, None)
            return
        self._call.budget.step()
        try:
            identity = await self._agents.identity.identify(self._facts)
        except PortError as error:
            if _caller_spoke(error):  # that push never left, and the gateway counts any before it
                doubted = in_doubt(self._facts, Slot.EMPLOYEE_ID, need_number=None)
                await self._record(self._facts, revised(self._facts, doubted))
                return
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
        tried = StepTried(article_id=goal.article_id, step=goal.step, result=result.attempt)
        await self._add_result(need, tried)

    async def _add_result(self, need: Need, tried: StepTried) -> None:
        """A later result for the same step stands, and the log keeps both."""
        self._progress_of(need).tried += (tried,)
        answered = tried.result is not AttemptResult.NO_ANSWER
        await self._call.log.add(
            Agent.CONVERSATION,
            InstructStep(
                kind=StepKind.INSTRUCT,
                article_id=tried.article_id,
                step=tried.step,
                test=tried.result,
            ),
            evidence=(tried.article_id,),
            result=StepResult.OK if answered else StepResult.UNKNOWN,
        )
        logged = self._call.logged.get(need.number, frozenset())
        self._call.logged[need.number] = logged | {self._call.log.steps[-1].seq}

    async def _pursue(self, goal: Goal) -> GoalResult:
        """The new facts are recorded first, which cancels anything decided on the old ones."""
        self._call.budget.step()
        result = await self._agents.conversation.pursue(goal, self._facts)
        if result.end is GoalEnd.SECURITY_CONCERN:
            self._call.concern = True  # before the facts, which the gateway may refuse
        if result.facts != self._facts:
            before = self._facts
            await self._record(before, result.facts)
            self._reopen(corrected_needs(before, self._facts))
            for progress in self._progress.values():
                progress.facts_changed()
        if result.end in _GONE:
            raise CallCannotGoOn(HandoffReason.NO_RESPONSE)
        return result

    async def _record(self, before: CallFacts | None, facts: CallFacts) -> None:
        """Facts the gateway refuses are not used."""
        await self._call.ports.approvals.facts_are(facts)
        self._facts = self._call.facts = facts
        for step in detail_steps(before, facts):
            await self._call.log.add(Agent.CONVERSATION, step)

    def _reopen(self, changed: frozenset[int]) -> None:
        """An answer that wrote nothing is forgotten, so it is not reported if the call ends
        first. A need already handed off stays with the person who has it."""
        for number, result in tuple(self._call.by_need.items()):
            moved = 0 in changed and result.case_type is CaseType.INCIDENT
            if result.handed_to or not (number in changed or moved):
                continue
            if result.wrote:
                self._corrected.add(number)
            else:
                del self._call.by_need[number]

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
        elif self._may_offer_a_deadline(need, decision.write):
            await self._offer_a_deadline(need)
        elif self._agreed == (action, self._facts.revision) or await self._agree(need, decision):
            await self._review_and_send(need, decision)

    def _may_offer_a_deadline(self, need: Need, write: ConfirmableWrite) -> bool:
        offered = self._progress_of(need).offered_deadline
        return self._call.offer_deadline and not offered and offers_a_deadline(write, need)

    async def _offer_a_deadline(self, need: Need) -> None:
        """DESK-RECORDS-2026 section 1 and DESK-ACCESS-2026 section 5. A caller rarely gives a
        deadline unasked, so they are asked once, before the write is proposed. One try: no
        answer is no deadline, and nobody is handed off for it. Triage then decides again, on
        the deadline if one was given.

        A time they gave and did not agree to when it was read back is dropped. Left as only
        heard, Triage would have to ask for it again, and an optional question would become
        one the call can fail on."""
        self._progress_of(need).offered_deadline = True
        await self._pursue(GetDetail(slot=Slot.DEADLINE, need_number=need.number, tries=1))
        before = self._facts
        given = detail_of(before, Slot.DEADLINE, need_number=need.number)
        if given is not None and given.status not in _USABLE:
            without = cleared(before, Slot.DEADLINE, need_number=need.number)
            await self._record(before, revised(before, without))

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
        goal = AgreeToWrite(
            need_number=need.number, action=decision.write, ticket_status=decision.ticket_status
        )
        result = await self._pursue(goal)
        if result.end is GoalEnd.GAVE_UP:
            await self._give_up_on(need, HandoffReason.CANNOT_DECIDE)
            return False
        answer, unchanged = result.confirmation, self._facts.revision == asked_on
        if answer is None:
            return False
        if not answer.agreed and result.attempt is not None:
            await self._call.ports.approvals.caller_answered(answer)
            await self._not_fixed_after_all(need, result.attempt)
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

    async def _not_fixed_after_all(self, need: Need, result: AttemptResult) -> None:
        """Back to the steps. The write is not held as declined, because a later step may fix the
        problem, and recording that would be the same write."""
        tried = self._progress_of(need).tried
        if not tried or tried[-1].result is not AttemptResult.FIXED:
            raise UnusableAnswer
        await self._add_result(need, tried[-1].model_copy(update={"result": result}))

    async def _review_and_send(self, need: Need, decision: Proceed) -> None:
        refused_for = self._progress_of(need).refused_for
        proposal = self._agents.ticket.propose(
            decision, self._facts, refused_for, self._call.steps_for(need.number)
        )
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
            kept = await self._call.handoffs.made(sent, decision.case_type)
            self._settle(need, handed_over(kept, sent.reason, decision.case_type))

    async def _send_if_approved(
        self, need: Need, decision: Proceed, proposal: WriteProposal
    ) -> Written | Rebuild | HandedOff | None:
        """None when the Critic refused, or when the caller spoke after their yes. They are then
        asked again, and what they said is the first thing heard."""
        if not await self._approved(need, decision, proposal):
            return None
        self._call.budget.step()
        try:
            return await self._agents.ticket.send(self._facts, proposal)
        except Blocked as blocked:
            if not _caller_spoke(blocked):
                raise
            self._agreed = None
            return None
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
                steps=self._call.steps_for(need.number),
                unresolved=self._progress_of(need).unresolved,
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
        if CriticCode.SUSPECTED_COMPROMISE in verdict.codes:
            self._call.concern = True  # no second round: security is told before anything else
            return False
        if not ABOUT_THE_TEXT.issuperset(verdict.codes):
            self._call.overlay.forget()  # the next decision is made from fresh reads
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

    def _settle(self, need: Need, result: NeedResult) -> None:
        self._call.by_need[need.number] = result
        self._corrected.discard(need.number)

    async def _hand_off(self, need: Need | None, decision: HandOff) -> None:
        security = is_compromise(decision)
        self._call.concern = self._call.concern or security  # until the handoff is made
        numbers = self._call.still_open() if need is None else (need.number,)
        summary = self._call.handoff_text(decision.reason, numbers)
        unsent = summary is not None and self._call.handoffs.holds(decision.queue)
        sent = await self._call.handoffs.through(self._agents.ticket, decision, summary)
        result = replace(from_handoff(decision, sent), unsent=unsent)
        if need is None or security:
            self._call.of_the_call.append(result)
            self._call.concern, self._over = False, True
        else:
            self._settle(need, result)

    async def _pass_on(self, need: Need, settled: NeedResult) -> None:
        """The record is written, and one call writes it once, so a person adds the change."""
        reason = HandoffReason.CANNOT_DECIDE
        summary = self._call.handoff_text(reason, (need.number,))
        unsent = summary is not None and self._call.handoffs.holds(self._call.follow_up)
        sent = await self._call.handoffs.direct(
            self._call.follow_up, reason, settled.case_type, summary
        )
        self._settle(need, replace(settled, handed_to=sent.queue, unsent=unsent))

    async def _give_up_on(self, need: Need, reason: HandoffReason) -> None:
        await self._call.give_up(reason, need.number)
        self._corrected.discard(need.number)
