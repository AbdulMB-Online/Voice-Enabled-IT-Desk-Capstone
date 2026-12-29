"""What every agent must do for the orchestrator, whoever builds it.

Add a new implementation to the lists here.
"""

from collections.abc import Callable

import pytest
from support.book import real_book
from support.call_agents import (
    SIGNED_IN,
    ScriptedConversation,
    ScriptedCritic,
    ScriptedIdentity,
    ScriptedTriage,
    detail,
    the_facts,
)
from support.gateway import NOTE, GuardedWorld, speech

from deskagent.adapters.no_model import NoModel
from deskagent.agents.conversation_config import load_settings
from deskagent.agents.critic import Critic
from deskagent.agents.critic_config import load_critic_config
from deskagent.agents.identity import Identity
from deskagent.agents.plugged_in import PluggedInTicket, PluggedInTriage
from deskagent.agents.spoken_config import load_spoken
from deskagent.agents.talking import TalkingConversation
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import (
    Agent,
    CallEnding,
    CaseType,
    CloseTurn,
    GetDetail,
    GoalEnd,
    HandedOff,
    HandOff,
    HandoffReason,
    NeedEnding,
    Outcome,
    Proceed,
    QueueId,
    ReviewRequest,
    RuleRef,
    Slot,
    TriageRequest,
)
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.ports import (
    Blocked,
    ConversationAgent,
    CriticAgent,
    IdentityAgent,
    TicketAgent,
    TriageAgent,
)

FACTS = the_facts(
    {"statement": "check my ticket", "ticket_ref": detail("IT-1001")},
    employee_number=detail("E40001"),
)
RULE = RuleRef(rule_id="records.1", policy_id="DESK-RECORDS-2026", section="1", section_hash="h")
HAND_OFF = HandOff(
    need_number=1,
    facts_revision=1,
    outcome=Outcome.SECURE_HANDOFF,
    case_type=CaseType.STATUS_FOLLOWUP,
    queue=QueueId("Q-APP-FOLLOWUP"),
    reason=HandoffReason.CANNOT_DECIDE,
)
ADD_NOTE = Proceed(
    need_number=1,
    facts_revision=1,
    outcome=Outcome.UPDATE_EXISTING,
    case_type=CaseType.STATUS_FOLLOWUP,
    write=NOTE,
    rules=(RULE,),
)


CONVERSATIONS: dict[str, Callable[[GuardedWorld], ConversationAgent]] = {
    "real": lambda world: TalkingConversation(
        world.ports(Agent.CONVERSATION),
        NoModel(),
        load_settings(),
        load_spoken(),
        load_triage_config().security,
        load_injection_signs(),
    ),
    "scripted": lambda world: ScriptedConversation(world.ports(Agent.CONVERSATION), FACTS),
}
IDENTITIES: dict[str, Callable[[GuardedWorld], IdentityAgent]] = {
    "real": lambda world: Identity(world.ports(Agent.IDENTITY)),
    "scripted": lambda world: ScriptedIdentity(SIGNED_IN),
}
TRIAGES: dict[str, Callable[[GuardedWorld], TriageAgent]] = {
    "plugged-in": lambda world: PluggedInTriage(
        world.ports(Agent.TRIAGE), NoModel(), load_triage_config(), real_book()
    ),
    "scripted": lambda world: ScriptedTriage(HAND_OFF),
}
TICKETS: dict[str, Callable[[GuardedWorld], TicketAgent]] = {
    "plugged-in": lambda world: PluggedInTicket(
        world.ports(Agent.TICKET), world.call_id, real_book()
    ),
}
CRITICS: dict[str, Callable[[GuardedWorld], CriticAgent]] = {
    "real": lambda world: Critic(
        world.ports(Agent.CRITIC), NoModel(), load_critic_config(), real_book()
    ),
    "scripted": lambda world: ScriptedCritic(world.ports(Agent.CRITIC)),
}


def each(made: dict[str, Callable[[GuardedWorld], object]]) -> pytest.MarkDecorator:
    return pytest.mark.parametrize("make", list(made.values()), ids=list(made))


@pytest.fixture
async def world() -> GuardedWorld:
    return await GuardedWorld().started()


@each(CONVERSATIONS)
async def test_conversation_opens_with_facts_about_this_call(make, world: GuardedWorld) -> None:
    other = GuardedWorld()
    opening = await other.ports(Agent.ORCHESTRATOR).line.start()

    assert (await make(world).open(opening)).call_id == world.call_id


@each(CONVERSATIONS)
async def test_conversation_returns_facts_no_older_than_it_was_given(
    make, world: GuardedWorld
) -> None:
    result = await make(world).pursue(GetDetail(slot=Slot.EMPLOYEE_ID, tries=1), FACTS)

    assert result.facts.revision >= FACTS.revision


@each(CONVERSATIONS)
async def test_conversation_that_learned_nothing_does_not_say_it_reached_the_goal(
    make, world: GuardedWorld
) -> None:
    world.answers(speech("the thing upstairs"))

    result = await make(world).pursue(GetDetail(slot=Slot.RESOURCE, need_number=1, tries=1), FACTS)

    assert not (result.end is GoalEnd.REACHED and result.facts == FACTS)


@each(CONVERSATIONS)
async def test_conversation_ends_the_call_when_it_finishes(make, world: GuardedWorld) -> None:
    for _ in range(2):  # one may be about how the need ended
        world.answers(speech("bye"))

    await make(world).finish(CallEnding(needs=(NeedEnding(outcome=Outcome.SECURE_HANDOFF),)), FACTS)

    assert isinstance(world.caller.turns[-1][1], CloseTurn)


@each(IDENTITIES)
async def test_identity_uses_at_most_two_attempts(make, world: GuardedWorld) -> None:
    assert (await make(world).identify(FACTS)).attempts <= 2


@each(TRIAGES)
async def test_triage_looks_for_a_compromise_without_reading_a_private_record(
    make, world: GuardedWorld
) -> None:
    before = len(world.desk.requests)

    await make(world).urgent(FACTS)

    assert len(world.desk.requests) == before


@each(TRIAGES)
async def test_triage_answers_about_the_need_and_the_facts_it_was_given(
    make, world: GuardedWorld
) -> None:
    decision = await make(world).decide(
        TriageRequest(facts=FACTS, need_number=1, identity=SIGNED_IN)
    )

    assert (decision.need_number, decision.facts_revision) == (1, FACTS.revision)


@each(TICKETS)
async def test_ticket_proposes_nothing_when_nothing_is_written(make, world: GuardedWorld) -> None:
    no_write = ADD_NOTE.model_copy(update={"outcome": Outcome.STATUS_ONLY, "write": None})

    assert make(world).propose(no_write, FACTS) is None


@each(TICKETS)
async def test_ticket_proposes_exactly_the_write_that_was_decided(
    make, world: GuardedWorld
) -> None:
    proposal = make(world).propose(ADD_NOTE, FACTS)

    assert proposal is not None and proposal.action == NOTE


@each(TICKETS)
async def test_ticket_sends_nothing_that_was_not_approved(make, world: GuardedWorld) -> None:
    ticket = make(world)
    await world.ports(Agent.ORCHESTRATOR).approvals.facts_are(FACTS)
    proposal = ticket.propose(ADD_NOTE, FACTS)

    with pytest.raises(Blocked):
        await ticket.send(FACTS, proposal)


@each(TICKETS)
async def test_ticket_returns_the_receipt_of_a_handoff(make, world: GuardedWorld) -> None:
    handed = await make(world).hand_off(HAND_OFF)

    assert isinstance(handed, HandedOff) and handed.confirmed


@each(CRITICS)
async def test_critic_answers_about_the_proposal_it_was_given(make, world: GuardedWorld) -> None:
    await world.ports(Agent.ORCHESTRATOR).approvals.facts_are(FACTS)
    proposal = world.proposal(NOTE)

    verdict = await make(world).review(
        ReviewRequest(proposal=proposal, decision=ADD_NOTE, facts=FACTS)
    )

    assert verdict.proposal_fingerprint == proposal.fingerprint
