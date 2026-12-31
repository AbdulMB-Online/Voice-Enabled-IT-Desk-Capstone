"""Which path a call takes through the agents."""

from dataclasses import replace

import pytest
from support.call_agents import (
    NOTE,
    ScriptedCritic,
    ScriptedTriage,
    compromise,
    detail,
    handed_off,
    handoff,
    proceed,
    the_facts,
    wants,
    written,
)
from support.calls import CallTest
from support.faults import Faulty
from support.limits import limits
from support.world import ANA, CLEO

from deskagent.contracts import (
    AccessLevel,
    Agent,
    AgreeToWrite,
    AttemptResult,
    CallContext,
    CallId,
    CaseType,
    Confirmation,
    CriticCode,
    CriticVerdict,
    Decision,
    DetailStatus,
    GetDetail,
    Goal,
    GoalEnd,
    GoalResult,
    HandoffReason,
    IdentityResult,
    IncidentAction,
    NeedMore,
    Outcome,
    Rebuild,
    RedactedText,
    ReviewRequest,
    Slot,
    StepKind,
    StepTried,
    StepWanted,
    TicketAction,
    TicketStatus,
    TicketType,
    TriageRequest,
    TryStep,
    Unresolved,
    Verification,
    WriteProposal,
)
from deskagent.contracts.facts import CallFacts
from deskagent.domain.conversation.filling import put, revised
from deskagent.domain.ticket.text import plain_text
from deskagent.orchestration.limits import CallLimitReached
from deskagent.ports import (
    AgentPorts,
    CallNotActive,
    ModelUnavailable,
    ReplyDidNotFit,
    ServiceUnreachable,
    StoreUnavailable,
    VerificationOutcomeUnknown,
)

FOLLOW_UP = ("handoff", "Q-APP-FOLLOWUP")
SECURITY = ("handoff", "Q-SECOPS")
NUMBER = {"employee_number": detail("E10001")}
REQUEST = TicketAction(
    type=TicketType.REQUEST,
    requester_id=ANA,
    subject_id="RES-1",
    assignee_group="GRP-ACCESS",
    access_level=AccessLevel.READ_ONLY,
    approver_id=CLEO,
)
DENIED = IdentityResult(verification=Verification.DENIED, attempts=1)
STATUS = TicketStatus(ticket_ref="IT-1001", state="pending_owner", owner="GRP-ACCESS")
STEP = NeedMore(need_number=1, facts_revision=1, wanted=StepWanted(article_id="KB-1", step=1))
WRONG = (CriticCode.WRONG_FIELDS,)
OVERCLAIMS = (CriticCode.SUMMARY_OVERCLAIMS,)


def reached(facts: CallFacts) -> GoalResult:
    return GoalResult(end=GoalEnd.REACHED, facts=facts)


def ends(end: GoalEnd, **more: object):
    def answer(_: Goal, facts: CallFacts) -> GoalResult:
        return GoalResult(end=end, facts=facts, **more)

    return answer


def declined(goal: Goal, facts: CallFacts) -> GoalResult:
    assert isinstance(goal, AgreeToWrite)
    no = Confirmation(
        action_fingerprint=goal.action.fingerprint,
        facts_revision=facts.revision,
        agreed=False,
        turn=1,
    )
    return GoalResult(end=GoalEnd.DECLINED, facts=facts, confirmation=no)


# One need


async def test_call_an_agreed_and_approved_write_is_made_once() -> None:
    test = CallTest()

    entry = await test.work()

    assert (test.writes, entry.outcome, entry.reference, entry.next_owner) == (
        [("note", "IT-1001")],
        Outcome.UPDATE_EXISTING,
        "IT-1001",
        "GRP-ACCESS",
    )


async def test_call_the_status_is_known_before_the_note_is_offered() -> None:
    test = CallTest(decisions=[proceed(ticket_status=STATUS)])

    await test.work()

    assert test.conversation.goals[0].ticket_status == STATUS


async def test_call_a_status_answer_writes_nothing() -> None:
    test = CallTest(decisions=[proceed(None)])

    entry = await test.work()

    assert (test.writes, entry.outcome) == ([], Outcome.STATUS_ONLY)


async def test_call_a_handoff_decision_is_sent_to_its_queue() -> None:
    test = CallTest(decisions=[handoff()])

    entry = await test.work()

    assert (test.writes, entry.next_owner) == ([FOLLOW_UP], "Q-APP-FOLLOWUP")


async def test_call_a_wanted_detail_is_asked_for_and_triage_is_asked_again() -> None:
    better = the_facts({"resource": detail("RES-1")}, revision=2)
    test = CallTest(decisions=[wants(Slot.RESOURCE), proceed(None)], steps=[reached(better)])

    await test.work()

    assert (test.conversation.goals, [r.facts.revision for r in test.triage.requests]) == (
        [GetDetail(slot=Slot.RESOURCE, need_number=1, tries=3)],
        [1, 2],
    )


async def test_call_a_wanted_step_is_tried_and_its_result_reaches_triage() -> None:
    test = CallTest(
        decisions=[STEP, proceed(None)],
        steps=[ends(GoalEnd.REACHED, attempt=AttemptResult.FIXED)],
    )

    await test.work()

    assert (test.conversation.goals, test.triage.requests[1].tried) == (
        [TryStep(need_number=1, article_id="KB-1", step=1)],
        (StepTried(article_id="KB-1", step=1, result=AttemptResult.FIXED),),
    )


@pytest.mark.parametrize("decision", [STEP, proceed()])
async def test_call_a_caller_who_gives_up_on_a_step_or_question_is_handed_off(
    decision: Decision,
) -> None:
    test = CallTest(decisions=[decision], steps=[ends(GoalEnd.GAVE_UP)])

    await test.work()

    assert (len(test.triage.requests), test.writes) == (1, [FOLLOW_UP])


async def test_call_a_step_cut_short_is_not_recorded_as_tried() -> None:
    test = CallTest(decisions=[STEP, proceed(None)], steps=[ends(GoalEnd.CHANGED)])

    await test.work()

    assert test.triage.requests[1].tried == ()


async def test_call_words_nobody_could_place_reach_the_critic() -> None:
    said = Unresolved(slot=Slot.DEVICE, said="the vale 14")
    test = CallTest(
        decisions=[wants(Slot.DEVICE), proceed()],
        steps=[ends(GoalEnd.UNRESOLVED, unresolved=said)],
    )

    await test.work()

    assert test.critic.reviewed[0].unresolved == said


async def test_call_words_nobody_could_place_reach_triage() -> None:
    said = Unresolved(slot=Slot.DEVICE, said="my old laptop")
    test = CallTest(
        decisions=[wants(Slot.DEVICE), proceed(None)],
        steps=[ends(GoalEnd.UNRESOLVED, unresolved=said)],
    )

    await test.work()

    assert test.triage.requests[1].unresolved == said


# Identity


def unverified(*steps: object, identity: IdentityResult | Exception = DENIED, **facts: object):
    test = CallTest(
        facts=the_facts(**facts),
        decisions=[wants(Slot.EMPLOYEE_ID), handoff(HandoffReason.VERIFICATION_DENIED)],
        steps=steps,
        identity=identity,
    )
    test.world.desk.behaviour(test.world.call_id).caller = None  # nobody is signed in
    return test


async def test_call_a_confirmed_number_goes_straight_to_identity() -> None:
    test = unverified(**NUMBER)

    entry = await test.work()

    assert (test.identity.asked, test.conversation.goals, entry.verification) == (
        1,
        [],
        Verification.DENIED,
    )


async def test_call_a_heard_number_is_confirmed_before_identity() -> None:
    test = unverified(
        reached(the_facts(revision=2, **NUMBER)), employee_number=detail("E10001", "heard")
    )

    await test.work()

    assert test.conversation.goals == [GetDetail(slot=Slot.EMPLOYEE_ID, tries=3)]


async def test_call_a_caller_who_cannot_give_a_number_is_never_pushed() -> None:
    test = unverified(ends(GoalEnd.GAVE_UP))

    entry = await test.work()

    assert (test.identity.asked, entry.verification) == (0, Verification.NOT_VERIFIED)


async def test_call_identity_is_asked_only_once() -> None:
    test = CallTest(facts=the_facts(**NUMBER), decisions=[wants(Slot.EMPLOYEE_ID)], identity=DENIED)
    test.world.desk.behaviour(test.world.call_id).caller = None

    await test.work()

    assert (test.identity.asked, test.writes) == (1, [FOLLOW_UP])


async def test_call_a_lost_push_answer_hands_off_without_asking_again() -> None:
    test = unverified(identity=VerificationOutcomeUnknown(), **NUMBER)

    entry = await test.work()

    assert (test.identity.asked, test.writes, entry.caller_employee_id) == (1, [FOLLOW_UP], "")


async def test_call_an_unverified_caller_can_never_reach_a_write() -> None:
    test = unverified()
    test.script.decisions = [proceed()]

    await test.work()

    assert test.writes == [FOLLOW_UP]


# Changes and interruptions


async def test_call_a_change_during_the_question_drops_the_decision() -> None:
    changed = the_facts({"resource": detail("RES-1")}, revision=2)
    test = CallTest(
        decisions=[proceed(), proceed(None)],
        steps=[GoalResult(end=GoalEnd.CHANGED, facts=changed)],
    )

    await test.work()

    assert (test.writes, [r.facts.revision for r in test.triage.requests]) == ([], [1, 2])


async def test_call_a_yes_given_with_a_change_is_asked_for_again() -> None:
    def yes_but(goal: Goal, facts: CallFacts) -> GoalResult:
        return reached(the_facts({"resource": detail("RES-1")}, revision=2))

    test = CallTest(steps=[yes_but])

    await test.work()

    assert (len(test.conversation.goals), test.writes) == (2, [("note", "IT-1001")])


async def test_call_a_confirmation_for_facts_that_changed_is_not_used() -> None:
    def yes_and_more(goal: Goal, _: CallFacts) -> GoalResult:
        assert isinstance(goal, AgreeToWrite)
        yes = Confirmation(
            action_fingerprint=goal.action.fingerprint, facts_revision=1, agreed=True, turn=1
        )
        changed = the_facts({"resource": detail("RES-1")}, revision=2)
        return GoalResult(end=GoalEnd.REACHED, facts=changed, confirmation=yes)

    test = CallTest(decisions=[proceed(), proceed(None)], steps=[yes_and_more])

    await test.work()

    assert (len(test.triage.requests), test.writes) == (2, [])


async def test_call_a_decision_about_other_facts_is_not_used() -> None:
    class Late:
        async def urgent(self, facts: CallFacts) -> None:
            return None

        async def decide(self, request: object):
            return proceed(facts_revision=9)

    test = CallTest()
    make = test.team._make
    test.team._make = lambda setup: type(a := make(setup))(**{**vars(a), "triage": Late()})

    await test.work()

    assert test.writes == [FOLLOW_UP]


# Security


async def test_call_a_compromise_goes_first_whatever_was_asked() -> None:
    test = CallTest(urgent_at={1: compromise()})

    entry = await test.work()

    assert (test.triage.requests, test.writes, entry.outcome, entry.next_owner) == (
        [],
        [("handoff", "Q-SECOPS")],
        Outcome.SECURITY_ESCALATION,
        "Q-SECOPS",
    )


async def test_call_a_compromise_raised_halfway_stops_the_write() -> None:
    raised = GoalResult(end=GoalEnd.SECURITY_CONCERN, facts=the_facts({}, {}, revision=2))
    test = CallTest(steps=[raised], urgent_at={2: compromise()})

    entry = await test.work()

    assert (test.writes, entry.case_type) == ([("handoff", "Q-SECOPS")], CaseType.SECURITY)


async def test_call_a_concern_triage_does_not_recognise_still_stops_the_call() -> None:
    test = CallTest(steps=[ends(GoalEnd.SECURITY_CONCERN)])

    await test.work()

    assert test.writes == [SECURITY]


async def test_call_a_late_concern_is_reported_over_an_earlier_write() -> None:
    test = CallTest(
        facts=the_facts({}, {}),
        decisions=[proceed(), wants(Slot.RESOURCE)],
        steps=[None, ends(GoalEnd.SECURITY_CONCERN)],
    )

    entry = await test.work()

    assert (test.writes, entry.outcome, entry.case_type, entry.next_owner) == (
        [("note", "IT-1001"), SECURITY],
        Outcome.SECURITY_ESCALATION,
        CaseType.SECURITY,
        "Q-SECOPS",
    )


def stale_concern(goal: Goal, facts: CallFacts) -> GoalResult:
    """Heard together with facts the gateway will not take."""
    older = the_facts({"resource": detail("RES-1")}, {}, revision=1)
    return GoalResult(end=GoalEnd.SECURITY_CONCERN, facts=older)


async def test_call_a_concern_outlives_facts_that_are_refused() -> None:
    test = CallTest(
        facts=the_facts({}, {}, revision=2),
        decisions=[wants(Slot.RESOURCE), proceed()],
        steps=[stale_concern],
    )

    await test.work()

    assert test.writes == [SECURITY]


@pytest.mark.parametrize(
    "error", [ModelUnavailable(), RuntimeError("bug"), CallLimitReached("steps")]
)
async def test_call_a_concern_outlives_a_failed_check(error: Exception) -> None:
    test = CallTest(decisions=[wants(Slot.RESOURCE)], steps=[ends(GoalEnd.SECURITY_CONCERN)])
    make = test.team._make

    def failing(setup: object):
        agents = make(setup)
        first = agents.triage.urgent

        async def urgent(facts: CallFacts) -> None:
            if test.conversation.goals:
                raise error
            await first(facts)

        agents.triage.urgent = urgent
        return agents

    test.team._make = failing

    entry = await test.work()

    assert (test.writes, entry.outcome) == ([SECURITY], Outcome.SECURITY_ESCALATION)


async def test_call_a_compromise_ticket_could_not_send_still_goes_to_security() -> None:
    test = CallTest(urgent_at={1: compromise()})
    make = test.team._make

    async def broken(_: object) -> None:
        raise StoreUnavailable

    def failing(setup: object):
        agents = make(setup)
        agents.ticket.hand_off = broken
        return agents

    test.team._make = failing

    await test.work()

    assert test.writes == [SECURITY]


async def test_call_a_concern_is_sent_even_after_an_ordinary_handoff() -> None:
    test = CallTest(
        facts=the_facts({}, {}),
        decisions=[handoff(), wants(Slot.RESOURCE)],
        steps=[ends(GoalEnd.SECURITY_CONCERN)],
    )

    await test.work()

    assert test.writes == [FOLLOW_UP, SECURITY]


async def test_call_each_set_of_facts_is_screened_once() -> None:
    test = CallTest(
        decisions=[wants(Slot.RESOURCE), wants(Slot.RESOURCE), proceed(None)],
        steps=[ends(GoalEnd.CHANGED), reached(the_facts({"scope": detail(3)}, revision=2))],
    )

    await test.work()

    assert test.triage.screened == [1, 2]


# A no from the caller


async def test_call_a_no_writes_nothing_and_tells_triage() -> None:
    test = CallTest(decisions=[proceed(), proceed(None)])
    test.caller.agrees = False

    await test.work()

    assert (test.writes, [r.declined for r in test.triage.requests]) == ([], [False, True])


async def test_call_the_same_write_after_a_no_is_handed_off() -> None:
    test = CallTest()
    test.caller.agrees = False

    await test.work()

    assert (test.writes, len(test.conversation.goals)) == ([FOLLOW_UP], 1)


async def test_call_a_declined_write_is_not_offered_again_after_a_change() -> None:
    test = CallTest(
        decisions=[proceed(), wants(Slot.RESOURCE), proceed(), proceed(None)],
        steps=[declined, reached(the_facts(revision=2))],
    )

    await test.work()

    assert (test.writes, test.triage.requests[-1].declined, len(test.conversation.goals)) == (
        [],
        True,
        2,
    )


# The Critic


async def test_call_a_refusal_returns_to_triage_with_its_codes() -> None:
    test = CallTest(refusals=[WRONG])

    await test.work()

    assert [r.refused_for for r in test.triage.requests] == [(), WRONG]


async def test_call_a_refused_proposal_is_never_reviewed_again() -> None:
    test = CallTest(refusals=[WRONG])

    await test.work()

    assert (len(test.critic.reviewed), test.writes) == (1, [FOLLOW_UP])


async def test_call_a_second_refusal_hands_off() -> None:
    test = CallTest(
        facts=the_facts({"resource": detail("RES-1")}),
        decisions=[proceed(), proceed(REQUEST), proceed()],
        refusals=[WRONG, WRONG],
    )

    await test.work()

    assert (len(test.critic.reviewed), test.writes) == (2, [FOLLOW_UP])


async def test_call_a_changed_action_needs_a_new_yes_after_a_refusal() -> None:
    test = CallTest(decisions=[proceed(), proceed(REQUEST)], refusals=[WRONG])

    await test.work()

    assert [goal.action for goal in test.conversation.goals] == [NOTE, REQUEST]


async def test_call_with_no_critic_writes_nothing() -> None:
    test = CallTest(refusals=[ModelUnavailable()])

    await test.work()

    assert test.writes == [FOLLOW_UP]


async def test_call_a_verdict_on_another_proposal_writes_nothing() -> None:
    test = CallTest()

    class Muddled:
        async def review(self, request: ReviewRequest) -> CriticVerdict:
            return CriticVerdict(proposal_fingerprint="another", approved=True)

    scripted = test.team._make
    test.team._make = lambda setup: replace(scripted(setup), critic=Muddled())
    await test.work()

    assert test.writes == [FOLLOW_UP]


async def test_call_a_text_refusal_is_reviewed_again_in_plain_words() -> None:
    test = CallTest(refusals=[OVERCLAIMS])

    await test.work()

    assert ([r.proposal.text for r in test.critic.reviewed][1:], test.writes) == (
        [plain_text(NOTE)],
        [("note", "IT-1001")],
    )


async def test_call_a_text_refused_twice_is_handed_off() -> None:
    test = CallTest(refusals=[OVERCLAIMS, OVERCLAIMS])

    await test.work()

    assert (len(test.critic.reviewed), test.writes) == (2, [FOLLOW_UP])


async def test_call_a_text_refusal_does_not_ask_the_caller_again() -> None:
    test = CallTest(refusals=[OVERCLAIMS])

    await test.work()

    assert [goal.action for goal in test.conversation.goals] == [NOTE]


@pytest.mark.parametrize("before", [(), (WRONG,)])
async def test_call_a_compromise_the_critic_sees_goes_straight_to_security(
    before: tuple[tuple[CriticCode, ...], ...],
) -> None:
    test = CallTest(
        facts=the_facts({"resource": detail("RES-1")}, {}),
        decisions=[proceed(), proceed(REQUEST)],
        refusals=[*before, (CriticCode.SUSPECTED_COMPROMISE,)],
    )

    entry = await test.work()

    assert (len(test.critic.reviewed), test.writes, entry.outcome) == (
        len(before) + 1,
        [SECURITY],
        Outcome.SECURITY_ESCALATION,
    )


class ReadingTriage(ScriptedTriage):
    """Reads the ticket before each decision, as the real one does."""

    def __init__(self, ports: AgentPorts, *decisions: Decision) -> None:
        super().__init__(*decisions)
        self._ports = ports

    async def decide(self, request: TriageRequest) -> Decision:
        context = CallContext(call_id=request.facts.call_id, client=Agent.TRIAGE)
        await self._ports.tickets.ticket(context, NOTE.ticket_ref)
        return await super().decide(request)


@pytest.mark.parametrize(("codes", "reads"), [(WRONG, 2), (OVERCLAIMS, 1)])
async def test_call_a_refusal_about_the_records_makes_triage_read_them_again(
    codes: tuple[CriticCode, ...], reads: int
) -> None:
    test = CallTest(refusals=[codes])
    scripted = test.team._make
    test.team._make = lambda setup: replace(
        scripted(setup), triage=ReadingTriage(setup.ports_for(Agent.TRIAGE), proceed())
    )

    await test.work()

    assert (await test.kinds()).count(StepKind.LOOKUP) == reads


class ReadingCritic(ScriptedCritic):
    def __init__(self, ports: AgentPorts) -> None:
        super().__init__(ports)
        self._tickets = ports.tickets

    async def review(self, request: ReviewRequest) -> CriticVerdict:
        context = CallContext(call_id=request.proposal.call_id, client=Agent.CRITIC)
        await self._tickets.ticket(context, NOTE.ticket_ref)
        return await super().review(request)


async def test_call_logs_a_record_the_critic_read_as_its_own() -> None:
    test = CallTest()
    scripted = test.team._make
    test.team._make = lambda setup: replace(
        scripted(setup), critic=ReadingCritic(setup.ports_for(Agent.CRITIC))
    )

    await test.work()

    assert [s.actor for s in await test.steps() if s.detail.kind is StepKind.LOOKUP] == [
        Agent.CRITIC
    ]


# What Ticket answers


def reworded() -> Rebuild:
    return Rebuild(
        proposal=WriteProposal(
            call_id=CallId("CALL-APP"),
            need_number=1,
            facts_revision=1,
            action=NOTE,
            text=RedactedText("The caller asked for an update."),
        )
    )


async def test_call_a_plainer_text_is_reviewed_again_before_it_is_sent() -> None:
    test = CallTest(sends=[reworded(), written("IT-1001")])

    entry = await test.work()

    assert ([r.proposal.text for r in test.critic.reviewed][1:], entry.reference) == (
        [reworded().proposal.text],
        "IT-1001",
    )


async def test_call_a_text_blocked_twice_is_handed_off() -> None:
    test = CallTest(sends=[reworded(), reworded()])

    await test.work()

    assert test.writes == [FOLLOW_UP]


@pytest.mark.parametrize(("confirmed", "owner"), [(True, "Q-APP-FOLLOWUP"), (False, "")])
async def test_call_a_write_ticket_handed_off_names_an_owner_only_when_confirmed(
    confirmed: bool, owner: str
) -> None:
    test = CallTest(sends=[handed_off(confirmed)])

    entry = await test.work()

    assert (entry.outcome, entry.next_owner) == (Outcome.SECURE_HANDOFF, owner)


async def test_call_an_owner_already_confirmed_survives_a_later_uncertain_handoff() -> None:
    test = CallTest(
        facts=the_facts({}, {}),
        decisions=[handoff(), proceed()],
        sends=[handed_off(confirmed=False)],
    )

    entry = await test.work()

    assert entry.next_owner == "Q-APP-FOLLOWUP"


# Several needs


async def test_call_two_needs_are_settled_in_the_order_raised() -> None:
    test = CallTest(facts=the_facts({}, {}), decisions=[proceed(None), handoff()])

    entry = await test.work()

    assert ([r.need_number for r in test.triage.requests], entry.outcome) == (
        [1, 2],
        Outcome.STATUS_ONLY,
    )


async def test_call_the_need_that_changed_a_record_is_the_one_reported() -> None:
    test = CallTest(facts=the_facts({}, {}), decisions=[handoff(), proceed()])

    entry = await test.work()

    assert (entry.outcome, test.writes) == (
        Outcome.UPDATE_EXISTING,
        [FOLLOW_UP, ("note", "IT-1001")],
    )


async def test_call_two_needs_for_one_queue_make_one_handoff() -> None:
    test = CallTest(facts=the_facts({}, {}), decisions=[handoff()])

    await test.work()

    assert test.writes == [FOLLOW_UP]


async def test_call_a_handoff_that_never_left_is_tried_again_for_the_next_need() -> None:
    test = CallTest(facts=the_facts({}, {}), decisions=[handoff()])
    lost = Faulty(test.service.handoffs, hand_off=[ServiceUnreachable(), ServiceUnreachable()])
    test.service = replace(test.service, handoffs=lost)

    entry = await test.work()

    assert (test.writes, entry.next_owner) == ([FOLLOW_UP], "Q-APP-FOLLOWUP")


async def test_call_two_needs_for_one_write_ask_and_write_once() -> None:
    test = CallTest(facts=the_facts({}, {}))

    await test.work()

    assert (len(test.conversation.goals), test.writes) == (1, [("note", "IT-1001")])


async def test_call_one_need_that_fails_does_not_lose_the_next() -> None:
    test = CallTest(facts=the_facts({}, {}), decisions=[ServiceUnreachable(), proceed()])

    await test.work()

    assert test.writes == [FOLLOW_UP, ("note", "IT-1001")]


async def test_call_a_compromise_drops_the_needs_still_open() -> None:
    test = CallTest(facts=the_facts({}, {}), decisions=[compromise(), proceed()])

    await test.work()

    assert (len(test.triage.requests), test.writes) == (1, [("handoff", "Q-SECOPS")])


async def test_call_with_nothing_understood_is_handed_off() -> None:
    test = CallTest(facts=the_facts().model_copy(update={"needs": ()}))

    await test.work()

    assert test.writes == [FOLLOW_UP]


# Corrections to a need already settled


def adds_deadline(status: str = "confirmed") -> GoalResult:
    facts = the_facts({"deadline": detail("15:00", status)}, {}, revision=2)
    return GoalResult(end=GoalEnd.CHANGED, facts=facts)


async def test_call_a_correction_to_a_written_need_goes_to_a_person() -> None:
    test = CallTest(
        facts=the_facts({}, {}),
        decisions=[proceed(), wants(Slot.RESOURCE), proceed(None)],
        steps=[None, adds_deadline()],
    )

    entry = await test.work()

    assert (test.writes, entry.outcome, entry.reference, entry.deadline) == (
        [("note", "IT-1001"), FOLLOW_UP],
        Outcome.UPDATE_EXISTING,
        "IT-1001",
        "15:00",
    )


async def test_call_a_correction_only_heard_is_not_reported_as_the_deadline() -> None:
    test = CallTest(
        facts=the_facts({}, {}),
        decisions=[proceed(), wants(Slot.RESOURCE), proceed(None)],
        steps=[None, adds_deadline("heard")],
    )

    assert (await test.work()).deadline is None


async def test_call_a_correction_to_an_unwritten_need_is_decided_again() -> None:
    test = CallTest(
        facts=the_facts({}, {}),
        decisions=[proceed(None), wants(Slot.RESOURCE), proceed(None)],
        steps=[adds_deadline()],
    )

    await test.work()

    assert [r.need_number for r in test.triage.requests] == [1, 2, 1, 2]


@pytest.mark.parametrize("end", [GoalEnd.SILENT, GoalEnd.HUNG_UP])
async def test_call_that_ends_after_a_correction_does_not_report_the_old_answer(
    end: GoalEnd,
) -> None:
    corrected = the_facts({"deadline": detail("15:00")}, {}, revision=2)
    test = CallTest(
        facts=the_facts({}, {}),
        decisions=[proceed(None), wants(Slot.RESOURCE)],
        steps=[GoalResult(end=end, facts=corrected)],
    )

    entry = await test.work()

    assert (entry.outcome, entry.reference, entry.next_owner) == (
        Outcome.SECURE_HANDOFF,
        "",
        "Q-APP-FOLLOWUP",
    )


async def test_call_a_need_already_handed_off_stays_with_that_person() -> None:
    test = CallTest(
        facts=the_facts({}, {}),
        decisions=[handoff(), wants(Slot.RESOURCE), proceed(None)],
        steps=[adds_deadline()],
    )

    await test.work()

    assert [r.need_number for r in test.triage.requests] == [1, 2, 2]


async def test_call_a_detail_said_again_unchanged_is_not_a_correction() -> None:
    given = {"deadline": detail("15:00")}
    again = {"deadline": {**detail("15:00"), "turn": 4}}
    changed = GoalResult(end=GoalEnd.CHANGED, facts=the_facts(again, {}, revision=2))
    test = CallTest(
        facts=the_facts(given, {}),
        decisions=[proceed(), wants(Slot.RESOURCE), proceed(None)],
        steps=[None, changed],
    )

    await test.work()

    assert test.writes == [("note", "IT-1001")]


@pytest.mark.parametrize(
    ("case_type", "asked"),
    [(CaseType.INCIDENT, [1, 2, 1, 2]), (CaseType.STATUS_FOLLOWUP, [1, 2, 2])],
)
async def test_call_a_new_location_reopens_only_incidents(
    case_type: CaseType, asked: list[int]
) -> None:
    moved = the_facts({}, {}, revision=2, location=detail({"site_id": "SITE-NORTH"}))
    settled = proceed(None, case_type=case_type)
    test = CallTest(
        facts=the_facts({}, {}, location=detail({"site_id": "SITE-SOUTH"})),
        decisions=[settled, wants(Slot.RESOURCE), settled],
        steps=[GoalResult(end=GoalEnd.CHANGED, facts=moved)],
    )

    await test.work()

    assert [r.need_number for r in test.triage.requests] == asked


async def test_call_a_location_first_given_later_does_not_reopen_a_written_incident() -> None:
    placed = the_facts({}, {}, revision=2, location=detail({"site_id": "SITE-NORTH"}))
    test = CallTest(
        facts=the_facts({}, {}),
        decisions=[
            proceed(case_type=CaseType.INCIDENT),
            wants(Slot.RESOURCE),
            proceed(None),
        ],
        steps=[None, GoalResult(end=GoalEnd.CHANGED, facts=placed)],
    )

    await test.work()

    assert test.writes == [("note", "IT-1001")]


# Limits


async def test_call_that_learns_nothing_is_handed_off() -> None:
    test = CallTest(
        decisions=[wants(Slot.RESOURCE)], steps=[ends(GoalEnd.CHANGED) for _ in range(9)]
    )

    await test.work()

    assert (len(test.triage.requests), test.writes) == (3, [FOLLOW_UP])


async def test_call_past_the_step_limit_is_handed_off() -> None:
    test = CallTest(settings=limits(steps=2))

    await test.work()

    assert test.writes == [FOLLOW_UP]


async def test_call_past_the_turn_limit_still_ends_with_a_close() -> None:
    test = CallTest(
        settings=limits(turns=1), decisions=[proceed(), proceed(NOTE)], facts=the_facts({}, {})
    )

    await test.work()

    assert test.world.desk.state(test.world.call_id).ended


@pytest.mark.parametrize("end", [GoalEnd.SILENT, GoalEnd.HUNG_UP])
async def test_call_a_caller_who_is_gone_is_not_asked_about_other_needs(end: GoalEnd) -> None:
    test = CallTest(facts=the_facts({}, {}), steps=[ends(end)])

    await test.work()

    assert (len(test.triage.requests), test.writes) == (1, [FOLLOW_UP])


async def test_call_that_ends_early_keeps_the_kind_of_case_triage_saw() -> None:
    asking = wants(Slot.TICKET_REF).model_copy(update={"case_type": CaseType.STATUS_FOLLOWUP})
    test = CallTest(decisions=[asking], steps=[ends(GoalEnd.SILENT)])

    assert (await test.work()).case_type is CaseType.STATUS_FOLLOWUP


async def test_call_a_detail_the_caller_cannot_give_hands_off_that_need() -> None:
    test = CallTest(facts=the_facts({}, {}), decisions=[wants(Slot.RESOURCE), proceed()])
    test.script.steps = [ends(GoalEnd.GAVE_UP)]

    await test.work()

    assert test.writes == [FOLLOW_UP, ("note", "IT-1001")]


# Offering a deadline

OFFERING = limits(offer_deadline=True)
A_FAULT = IncidentAction(service_id="SVC-1", site_id="SITE-1", affected_count=3)


async def test_call_a_deadline_is_offered_once_before_the_caller_is_asked_to_agree() -> None:
    """DESK-RECORDS-2026 section 1: offer to add context, such as a deadline."""
    test = CallTest(settings=OFFERING)

    await test.work()

    assert [
        goal if isinstance(goal, GetDetail) else type(goal).__name__
        for goal in test.conversation.goals
    ] == [GetDetail(slot=Slot.DEADLINE, need_number=1, tries=1), "AgreeToWrite"]


async def test_call_a_caller_with_no_deadline_to_give_still_gets_the_write() -> None:
    """One try, and no answer is no deadline: nobody is handed off for it."""
    test = CallTest(settings=OFFERING, steps=[ends(GoalEnd.GAVE_UP)])

    await test.work()

    assert test.writes == [("note", "IT-1001")]


async def test_call_a_deadline_the_caller_gives_is_what_triage_decides_on() -> None:
    def by_three(_: Goal, facts: CallFacts) -> GoalResult:
        told = put(
            facts, Slot.DEADLINE, "15:00", turn=2, need_number=1, status=DetailStatus.CONFIRMED
        )
        return reached(revised(facts, told))

    test = CallTest(settings=OFFERING, steps=[by_three])

    await test.work()

    assert [
        request.facts.needs[0].deadline and request.facts.needs[0].deadline.value
        for request in test.triage.requests
    ] == [None, "15:00"]


def heard_and_not_agreed(_: Goal, facts: CallFacts) -> GoalResult:
    """They gave a time and answered the read-back with "okay", which is no yes."""
    told = put(facts, Slot.DEADLINE, "15:00", turn=2, need_number=1, status=DetailStatus.HEARD)
    return GoalResult(end=GoalEnd.GAVE_UP, facts=revised(facts, told))


async def test_call_a_deadline_never_agreed_in_the_offer_is_dropped() -> None:
    """The question is optional, so an unagreed answer must not become a detail Triage needs."""
    test = CallTest(settings=OFFERING, steps=[heard_and_not_agreed])

    await test.work()

    assert [request.facts.needs[0].deadline for request in test.triage.requests] == [None, None]


async def test_call_a_deadline_never_agreed_in_the_offer_still_gets_the_write() -> None:
    test = CallTest(settings=OFFERING, steps=[heard_and_not_agreed])

    await test.work()

    assert test.writes == [("note", "IT-1001")]


async def test_call_no_deadline_is_offered_for_a_fault() -> None:
    test = CallTest(settings=OFFERING, decisions=[proceed(A_FAULT)])

    await test.work()

    assert [type(goal).__name__ for goal in test.conversation.goals] == ["AgreeToWrite"]


async def test_call_no_deadline_is_offered_when_the_setting_is_off() -> None:
    test = CallTest()

    await test.work()

    assert [type(goal).__name__ for goal in test.conversation.goals] == ["AgreeToWrite"]


# Asking what goes wrong

THIN = {"service": detail("SVC-1"), "symptom": detail("it is broken", "heard")}


def symptoms(test: CallTest) -> list[str | None]:
    """The symptom Triage was shown each time it was asked."""
    held = [request.facts.needs[0].symptom for request in test.triage.requests]
    return [None if detail is None else detail.value for detail in held]


async def test_call_a_symptom_triage_asks_for_again_is_put_aside_and_asked_for_once() -> None:
    seen: list[tuple[Goal, object]] = []

    def no_answer(goal: Goal, facts: CallFacts) -> GoalResult:
        seen.append((goal, facts.needs[0].symptom))
        return GoalResult(end=GoalEnd.GAVE_UP, facts=facts)

    test = CallTest(
        facts=the_facts(THIN), decisions=[wants(Slot.SYMPTOM), proceed(None)], steps=[no_answer]
    )

    await test.work()

    assert seen == [(GetDetail(slot=Slot.SYMPTOM, need_number=1, tries=1), None)]


async def test_call_a_symptom_nobody_bettered_stands_and_nothing_is_handed_off() -> None:
    test = CallTest(
        facts=the_facts(THIN),
        decisions=[wants(Slot.SYMPTOM), proceed(None)],
        steps=[ends(GoalEnd.GAVE_UP)],
    )

    await test.work()

    assert (symptoms(test), test.writes) == (["it is broken", "it is broken"], [])


async def test_call_a_better_symptom_is_what_triage_decides_on() -> None:
    def better(_: Goal, facts: CallFacts) -> GoalResult:
        told = put(facts, Slot.SYMPTOM, "it will not save", turn=2, need_number=1)
        return reached(revised(facts, told))

    test = CallTest(
        facts=the_facts(THIN), decisions=[wants(Slot.SYMPTOM), proceed(None)], steps=[better]
    )

    await test.work()

    assert symptoms(test) == ["it is broken", "it will not save"]


@pytest.mark.parametrize("error", [ReplyDidNotFit(), RuntimeError("bug"), CallNotActive()])
async def test_call_any_failure_ends_in_a_handoff(error: Exception) -> None:
    test = CallTest(steps=[error])

    await test.work()

    assert test.writes == [FOLLOW_UP]


# The step log


async def test_call_logs_each_step_it_took() -> None:
    test = CallTest(facts=the_facts({"ticket_ref": detail("IT-1001")}, **NUMBER))

    await test.work()

    assert await test.kinds() == [
        StepKind.VERIFY,
        StepKind.READ_BACK,
        StepKind.READ_BACK,
        StepKind.DECISION,
        StepKind.CRITIC_REVIEW,
        StepKind.WRITE,
    ]


async def test_call_the_critic_sees_the_steps_so_far() -> None:
    test = CallTest()

    await test.work()

    assert [step.detail.kind for step in test.critic.reviewed[0].steps] == [
        StepKind.VERIFY,
        StepKind.DECISION,
    ]


async def test_call_the_critic_sees_only_the_steps_tried_for_the_need_under_review() -> None:
    """Both needs use the same article. The first was fixed, which says nothing of the second."""
    test = CallTest(
        facts=the_facts({}, {"resource": detail("RES-1")}),
        decisions=[STEP, proceed(), STEP, proceed(REQUEST)],
        steps=[
            ends(GoalEnd.REACHED, attempt=AttemptResult.FIXED),
            None,
            ends(GoalEnd.REACHED, attempt=AttemptResult.STILL_FAILING),
        ],
    )

    await test.work()

    assert [
        [step.detail.test for step in asked.steps if step.detail.kind is StepKind.INSTRUCT]
        for asked in test.critic.reviewed
    ] == [[AttemptResult.FIXED], [AttemptResult.STILL_FAILING]]


SOLVED = TicketAction(
    type=TicketType.INCIDENT,
    requester_id=ANA,
    subject_id="SVC-1",
    assignee_group="GRP-PLATFORM",  # the small world has no desk group
    state="resolved_first_contact",
    article_id="KB-1",
)
STEP_2 = STEP.model_copy(update={"wanted": StepWanted(article_id="KB-1", step=2)})
WORKED = ends(GoalEnd.REACHED, attempt=AttemptResult.FIXED)


def still_broken(goal: Goal, facts: CallFacts) -> GoalResult:
    update = {"attempt": AttemptResult.STILL_FAILING}
    return declined(goal, facts).model_copy(update=update)


async def test_call_a_fix_that_did_not_last_goes_back_to_triage_as_a_failed_step() -> None:
    test = CallTest(decisions=[STEP, proceed(SOLVED), proceed(None)], steps=[WORKED, still_broken])

    await test.work()

    results = [AttemptResult.FIXED, AttemptResult.STILL_FAILING]
    asked = test.triage.requests[-1]
    assert (asked.declined, asked.tried) == (
        False,
        tuple(StepTried(article_id="KB-1", step=1, result=result) for result in results),
    )


async def test_call_a_fix_that_did_not_last_is_in_the_step_log() -> None:
    test = CallTest(
        decisions=[STEP, proceed(SOLVED), proceed()], steps=[WORKED, still_broken, None]
    )

    await test.work()

    (seen,) = test.critic.reviewed
    assert [step.detail.test for step in seen.steps if step.detail.kind is StepKind.INSTRUCT] == [
        AttemptResult.FIXED,
        AttemptResult.STILL_FAILING,
    ]


async def test_call_a_later_step_that_fixes_it_may_still_be_recorded() -> None:
    test = CallTest(
        facts=the_facts({"service": detail("SVC-1")}),
        decisions=[STEP, proceed(SOLVED), STEP_2, proceed(SOLVED)],
        steps=[WORKED, still_broken, WORKED, None],
    )

    await test.work()

    assert [kind for kind, _ in test.writes] == ["ticket"]


async def test_call_a_failed_step_nobody_said_was_fixed_is_not_believed() -> None:
    test = CallTest(decisions=[proceed(SOLVED)], steps=[still_broken])

    await test.work()

    assert test.writes == [FOLLOW_UP]


async def test_call_the_handoff_step_names_its_actor() -> None:
    test = CallTest(decisions=[handoff()])

    await test.work()

    assert (await test.steps())[-1].actor is Agent.TICKET


async def test_call_the_callers_laptop_is_remembered_when_other_facts_change() -> None:
    said = Unresolved(slot=Slot.DEVICE, said="my old laptop")
    later = the_facts({"resource": detail("RES-1")}, revision=2)
    test = CallTest(
        decisions=[wants(Slot.DEVICE), wants(Slot.RESOURCE), proceed(None)],
        steps=[ends(GoalEnd.UNRESOLVED, unresolved=said), reached(later)],
    )

    await test.work()

    assert test.triage.requests[2].unresolved == said
