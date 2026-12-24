"""The call flow the client approved, with both of its loops, on one phone call."""

from collections.abc import Sequence
from typing import Any

from support.call_agents import (
    ScriptedConversation,
    ScriptedCritic,
    ScriptedTriage,
    detail,
    proceed,
    the_facts,
    wants,
)
from support.calls import CallTest
from support.world import ANA, CLEO

from deskagent.agents.plugged_in import PluggedInTicket
from deskagent.contracts import (
    Agent,
    CriticCode,
    GoalEnd,
    GoalResult,
    IdentityResult,
    Outcome,
    ResourceId,
    Slot,
    TicketAction,
    TicketType,
    Verification,
)
from deskagent.orchestration.team import CallAgents, CallSetup

REQUEST = TicketAction(
    type=TicketType.REQUEST,
    requester_id=ANA,
    subject_id=ResourceId("RES-1"),
    assignee_group="GRP-ACCESS",
    access_level="read-only",
    approver_id=CLEO,
)
FOR_REQUEST = {"outcome": Outcome.NEW_REQUEST, "case_type": "service_request", "reference": None}


class Heard:
    """Writes down who was asked for what, and passes the question on."""

    def __init__(self, name: str, agent: object, asked: list[str]) -> None:
        self._name, self._agent, self._asked = name, agent, asked

    def __getattr__(self, method: str) -> Any:
        real = getattr(self._agent, method)

        def passed_on(*args: object) -> object:
            self._asked.append(f"{self._name}.{method}")
            return real(*args)

        return passed_on


class PushOnce:
    def __init__(self, test: CallTest) -> None:
        self._test = test

    async def identify(self, _: object) -> IdentityResult:
        ports = self.ports
        await ports.identity.verify(self._test.world.context(Agent.IDENTITY), ANA)
        return IdentityResult(verification=Verification.VERIFIED_PUSH, employee_id=ANA, attempts=1)


async def walk() -> tuple[CallTest, Sequence[str], Any]:
    asked: list[str] = []
    test = CallTest(call="CALL-PUSH")
    call_id = test.world.call_id
    unread = the_facts(employee_number=detail("E10001", "heard"), call_id=call_id)
    known = the_facts(employee_number=detail("E10001"), call_id=call_id, revision=2)
    complete = the_facts(
        {"resource": detail("RES-1")},
        employee_number=detail("E10001"),
        call_id=call_id,
        revision=3,
    )
    identity = PushOnce(test)

    def agents(setup: CallSetup) -> CallAgents:
        ports_for = setup.ports_for
        identity.ports = ports_for(Agent.IDENTITY)
        conversation = ScriptedConversation(
            ports_for(Agent.CONVERSATION),
            unread,
            [
                GoalResult(end=GoalEnd.REACHED, facts=known),
                GoalResult(end=GoalEnd.REACHED, facts=complete),
            ],
        )
        triage = ScriptedTriage(
            wants(Slot.EMPLOYEE_ID),
            wants(Slot.EMPLOYEE_ID),
            wants(Slot.RESOURCE),
            proceed(),  # the Critic finds this is the wrong write
            proceed(REQUEST, **FOR_REQUEST),
        )
        critic = ScriptedCritic(ports_for(Agent.CRITIC), (CriticCode.WRONG_TARGET,))
        ticket = PluggedInTicket(ports_for(Agent.TICKET), setup.call_id, setup.book)
        made = {
            "conversation": conversation,
            "identity": identity,
            "triage": triage,
            "ticket": ticket,
            "critic": critic,
        }
        return CallAgents(**{name: Heard(name, agent, asked) for name, agent in made.items()})

    test.team._make = agents
    return test, asked, await test.work()


async def test_thirteen_steps_ask_the_agents_in_the_approved_order() -> None:
    _, asked, _ = await walk()

    assert [name for name in asked if name != "triage.urgent"] == [
        "conversation.open",  # steps 1 to 3
        "triage.decide",  # 4 and 5: who is calling?
        "conversation.pursue",  # 6 and 7: the number is read back
        "triage.decide",
        "identity.identify",  # 3.1
        "triage.decide",  # the inner loop: something is still missing
        "conversation.pursue",
        "triage.decide",
        "conversation.pursue",  # 6 to 8: the action is read back, and agreed
        "ticket.propose",  # 9
        "critic.review",  # 10 to 12: a no
        "triage.decide",  # the outer loop: back to step 4
        "conversation.pursue",
        "ticket.propose",
        "critic.review",  # a yes
        "ticket.send",  # 13
        "conversation.finish",
    ]


async def test_thirteen_steps_end_in_one_write_the_caller_agreed_to() -> None:
    test, _, _ = await walk()

    assert [(w.kind.value, w.target, w.confirmed) for w in test.world.desk.writes] == [
        ("ticket", "RES-1", True)
    ]


async def test_thirteen_steps_break_no_rule_of_the_service() -> None:
    test, _, _ = await walk()

    assert test.world.desk.violations == []


async def test_thirteen_steps_report_the_verified_caller_and_the_new_request() -> None:
    _, _, entry = await walk()

    assert (entry.outcome, entry.verification, entry.caller_employee_id, entry.reference) == (
        Outcome.NEW_REQUEST,
        Verification.VERIFIED_PUSH,
        ANA,
        "IT-5001",
    )
