"""A caller who speaks after their yes, before the write or the push leaves (VOI-12)."""

from dataclasses import replace

from support.call_agents import (
    NOTE,
    ScriptedConversation,
    ScriptedTriage,
    detail,
    handoff,
    proceed,
    the_facts,
    wants,
)
from support.calls import CallTest
from support.faults import Faulty
from support.gateway import speech
from support.world import ANA, BEN

from deskagent.adapters.no_model import NoModel
from deskagent.agents.conversation_config import load_settings
from deskagent.agents.identity import Identity
from deskagent.agents.spoken_config import load_spoken
from deskagent.agents.talking import TalkingConversation
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import (
    Agent,
    AgreeToWrite,
    CallContext,
    CallerEvent,
    CallFacts,
    ConfirmDetailTurn,
    CriticVerdict,
    Decision,
    EmployeeId,
    GetDetail,
    Goal,
    GoalResult,
    HeardEvent,
    HeardSpeech,
    IdentityResult,
    Receipt,
    ReviewRequest,
    Slot,
    SubmissionEntry,
    TriageRequest,
    VerificationReply,
)
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import (
    AgentPorts,
    CriticAgent,
    IdentityAgent,
    IdentityVerifier,
    ServiceUnreachable,
)

WRITTEN = ("note", "IT-1001")
FOLLOW_UP = ("handoff", "Q-APP-FOLLOWUP")


class LateCall(CallTest):
    """The caller says yes, then one of these each time the Critic is reviewing."""

    def __init__(self, *late: CallerEvent) -> None:
        super().__init__()
        self.late = list(late)

    def _agents(self, setup: CallSetup) -> CallAgents:
        agents = super()._agents(setup)
        self.conversation = AsksAgain(setup.ports_for(Agent.CONVERSATION), self.script.facts)
        return replace(
            agents, conversation=self.conversation, critic=WhileReviewing(self, agents.critic)
        )

    @property
    def times_asked(self) -> int:
        return sum(isinstance(goal, AgreeToWrite) for goal in self.conversation.goals)


class AsksAgain(ScriptedConversation):
    """Repeats the question when it was talked over with something that is not a no."""

    async def ask(self, goal: AgreeToWrite, facts: CallFacts) -> GoalResult:
        result = await super().ask(goal, facts)
        heard = self.replies[-1].events
        talked_over = any(isinstance(e, HeardSpeech) and e.barge_in for e in heard)
        return await self.ask(goal, facts) if talked_over and not _says_no(heard) else result


def _says_no(events: tuple[HeardEvent, ...]) -> bool:
    return any(isinstance(e, HeardSpeech) and e.nbest[0].text.startswith("no") for e in events)


class WhileReviewing:
    def __init__(self, call: LateCall, critic: CriticAgent) -> None:
        self._call = call
        self._critic = critic

    async def review(self, request: ReviewRequest) -> CriticVerdict:
        if self._call.late:
            self._call.caller.speaks_late(self._call.world.call_id, self._call.late.pop(0))
        return await self._critic.review(request)


async def worked(*late: CallerEvent) -> tuple[LateCall, SubmissionEntry]:
    call = LateCall(*late)
    return call, await call.work()


async def test_a_no_said_after_the_yes_means_nothing_is_written() -> None:
    call, _ = await worked(speech("no, do not", barge_in=True))

    assert WRITTEN not in call.writes


async def test_a_caller_who_spoke_after_the_yes_is_asked_again() -> None:
    call, _ = await worked(speech("no, do not", barge_in=True))

    assert [goal.action for goal in call.conversation.goals if isinstance(goal, AgreeToWrite)] == [
        NOTE,
        NOTE,
    ]


async def test_a_caller_who_still_agrees_gets_one_write() -> None:
    call, _ = await worked(speech("wait", barge_in=True))

    assert call.writes == [WRITTEN]


async def test_a_caller_who_never_stops_talking_is_handed_off() -> None:
    call, _ = await worked(*[speech("wait", barge_in=True)] * 10)

    assert call.writes == [FOLLOW_UP]


async def test_a_caller_who_said_nothing_more_is_asked_once() -> None:
    call, _ = await worked()

    assert (call.times_asked, call.writes) == (1, [WRITTEN])


class LateNote(LateCall):
    """No note gets through, and the caller speaks once the first has failed."""

    def __init__(self) -> None:
        super().__init__()
        self.sent = 0
        writes = Faulty(self.service.ticket_writes)
        writes.add_note = self.add_note
        self.service = replace(self.service, ticket_writes=writes)

    async def add_note(self, *_: object) -> Receipt:
        self.sent += 1
        if self.sent == 1:
            self.caller.speaks_late(self.world.call_id, speech("wait", barge_in=True))
        raise ServiceUnreachable


async def test_a_new_yes_does_not_allow_a_third_send() -> None:
    call = LateNote()
    await call.work()

    assert (call.sent, call.times_asked, call.writes) == (2, 2, [FOLLOW_UP])


# Before the push that verifies the caller


class LateNumber(CallTest):
    """The caller agrees to their number, then says one of these each time before a push."""

    def __init__(
        self, *late: CallerEvent, call: str = "CALL-PUSH", during_wait: CallerEvent | None = None
    ) -> None:
        heard = the_facts(employee_number=detail("E10001", "heard"), call_id=call)
        super().__init__(call=call, facts=heard)
        self.late = list(late)
        self.pushes = Pushes(self, self.service.identity, during_wait)
        self.service = replace(self.service, identity=self.pushes)

    def _agents(self, setup: CallSetup) -> CallAgents:
        return replace(
            super()._agents(setup),
            conversation=ReadsBack(setup.ports_for(Agent.CONVERSATION), self.script.facts),
            identity=BeforeThePush(self, Identity(setup.ports_for(Agent.IDENTITY))),
            triage=WhoFirst(),
        )

    def says(self, event: CallerEvent) -> None:
        self.caller.speaks_late(self.world.call_id, event)

    @property
    def read_back(self) -> list[str]:
        """The numbers, for each read-back that was answered in turn and not talked over."""
        return [turn.value for _, turn in self.caller.turns if isinstance(turn, ConfirmDetailTurn)]


class ReadsBack(ScriptedConversation):
    """The real Conversation gets the number. The rest is scripted."""

    def __init__(self, ports: AgentPorts, facts: CallFacts) -> None:
        super().__init__(ports, facts)
        security = load_triage_config().security
        self._real = TalkingConversation(
            ports, NoModel(), load_settings(), load_spoken(), security, load_injection_signs()
        )

    async def pursue(self, goal: Goal, facts: CallFacts) -> GoalResult:
        pursue = self._real.pursue if isinstance(goal, GetDetail) else super().pursue
        return await pursue(goal, facts)


class WhoFirst(ScriptedTriage):
    """Asks who is calling until Identity has answered, as the real one does."""

    async def decide(self, request: TriageRequest) -> Decision:
        if request.identity is None:
            self._decisions = [wants(Slot.EMPLOYEE_ID)]
        else:
            self._decisions = [proceed() if request.identity.employee_id else handoff()]
        return await super().decide(request)


class BeforeThePush:
    def __init__(self, call: LateNumber, identity: IdentityAgent) -> None:
        self._call = call
        self._identity = identity

    async def identify(self, facts: CallFacts) -> IdentityResult:
        if self._call.late:
            self._call.says(self._call.late.pop(0))
        return await self._identity.identify(facts)


class Pushes:
    """Every push that left, and what the caller says once the first has."""

    def __init__(
        self, call: LateNumber, real: IdentityVerifier, then: CallerEvent | None = None
    ) -> None:
        self._call = call
        self._real = real
        self._then = then
        self.sent: list[str] = []

    async def verify(self, context: CallContext, employee_id: EmployeeId) -> VerificationReply:
        self.sent.append(employee_id)
        then, self._then = self._then, None
        if then is not None:
            self._call.says(then)
        return await self._real.verify(context, employee_id)


async def verified(call: LateNumber) -> LateNumber:
    await call.work()
    return call


async def test_a_caller_silent_after_their_number_gets_one_push() -> None:
    call = await verified(LateNumber())

    assert (call.read_back, call.pushes.sent, call.writes) == (["E10001"], [ANA], [WRITTEN])


async def test_a_no_to_the_number_after_the_yes_means_no_push() -> None:
    call = await verified(LateNumber(speech("no, that is wrong", barge_in=True)))

    assert (call.pushes.sent, call.writes) == ([], [FOLLOW_UP])


async def test_a_number_corrected_after_the_yes_is_the_one_pushed() -> None:
    call = await verified(LateNumber(speech("no, it is E10002", barge_in=True)))

    assert call.pushes.sent == [BEN]


async def test_a_number_talked_over_is_read_back_again_before_the_push() -> None:
    call = await verified(LateNumber(speech("wait", barge_in=True)))

    assert (call.read_back, call.pushes.sent) == (["E10001"] * 2, [ANA])


async def test_a_caller_who_never_stops_talking_gets_no_push() -> None:
    call = await verified(LateNumber(*[speech("wait", barge_in=True)] * 10))

    assert (call.pushes.sent, call.writes) == ([], [FOLLOW_UP])


async def test_speech_before_a_second_push_leaves_only_that_one() -> None:
    late = speech("wait", barge_in=True)
    call = await verified(LateNumber(call="CALL-OUTAGE", during_wait=late))

    assert (call.pushes.sent, call.world.desk.violations) == ([ANA, ANA], [])


async def test_a_number_corrected_after_a_push_went_out_is_handed_off() -> None:
    late = speech("no, it is E10002", barge_in=True)
    call = await verified(LateNumber(call="CALL-OUTAGE", during_wait=late))

    assert (call.pushes.sent, call.writes) == ([ANA], [FOLLOW_UP])
