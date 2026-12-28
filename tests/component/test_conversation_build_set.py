"""Every answer spoken in the build set becomes the fact its call script accepts (VOI-13).

It runs behind the guard gateway and with no model, which is also how the desk works when
every model is down. The model's own reading of the openings is checked once VOI-7 can record it.
"""

import json
from dataclasses import dataclass, field

import pytest
from support.loader import load_build_set
from support.resilience import no_wait
from support.spoken_answers import DATASET, SpokenAnswer, plain, spoken_answers

from deskagent.adapters.caller_text import screen_events
from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import FakeDesk, FakeWorld, fake_ports
from deskagent.adapters.memory import MemoryStores
from deskagent.agents.conversation import Conversation
from deskagent.agents.conversation_config import load_settings
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    CallId,
    Contract,
    HeardReply,
    HeardSpeech,
    ModelRole,
    Slot,
)
from deskagent.guardrails.gateway import GuardGateway
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.observability.tracer import Tracer
from deskagent.ports import AgentPorts, ModelUnavailable
from deskagent.ports.llm import ReplyT

# Scenarios whose spoken answer is wrong or missing on purpose. The read-back, the keypad or
# the caller puts them right, which is VOI-14 and VOI-16.
WRONG_ON_PURPOSE = {
    Slot.EMPLOYEE_ID: ("V03", "V04", "V13"),
    Slot.TICKET_REF: ("S04", "S05", "S06", "S15"),
    Slot.SCOPE: ("C03", "C04"),
    Slot.PRINCIPAL: ("S12",),  # wrongly believes the ticket is their own
}
# A misheard name is often another real one, so these are nearly always right, not always.
SMALLEST_SHARE_RIGHT = {Slot.RESOURCE: 0.98, Slot.SERVICE: 0.98, Slot.LOCATION: 0.98}
# Misheard as another real name, or two buildings said. The read-back puts these right. Any other
# miss, or one that is now read correctly, has to be looked at.
KNOWN_MISSES = {
    Slot.RESOURCE: {"CALL-B043", "CALL-B224", "CALL-B287", "CALL-B319", "CALL-B343"},
    Slot.LOCATION: {"CALL-B186"},
}
MOST_SENT_TO_THE_MODEL = 0.1
CHECKED = (
    Slot.EMPLOYEE_ID,
    Slot.TICKET_REF,
    Slot.RESOURCE,
    Slot.SERVICE,
    Slot.LOCATION,
    Slot.PRINCIPAL,
    Slot.SCOPE,
    Slot.DEADLINE,
    Slot.ACCESS_LEVEL,
)


@dataclass
class NoModel:
    asked: list[str] = field(default_factory=list)

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        self.asked.append(prompt)
        raise ModelUnavailable


def answers(slot: Slot) -> list[SpokenAnswer]:
    skipped = WRONG_ON_PURPOSE.get(slot, ())
    return [
        answer
        for answer in spoken_answers(slot.value)
        if answer.accepted and DATASET["scripts"][answer.call_id]["typology"][:3] not in skipped
    ]


@pytest.fixture(scope="module")
def world() -> FakeWorld:
    return load_build_set()


async def behind_the_gateway(world: FakeWorld, call_id: CallId) -> AgentPorts:
    memory = MemoryStores().ports()
    started = next(call.started_at for call in world.calls if call.call_id == call_id)
    gateway = GuardGateway(
        fake_ports(FakeDesk(world)),
        journal=memory.journal,
        tracer=Tracer(memory.traces, FixedClock(started)),
        persistence=PersistenceReport("memory"),
        screen_events=screen_events,
        templates={},
        resend=no_wait(),
        injection=load_injection_signs(),
    )
    call = gateway.open(call_id)
    await call.ports_for(Agent.ORCHESTRATOR).line.start()
    return call.ports_for(Agent.CONVERSATION)


async def facts_from(world: FakeWorld, slot: Slot, answer: SpokenAnswer) -> tuple[CallFacts, bool]:
    call_id = CallId(answer.call_id)
    ports, settings, model = await behind_the_gateway(world, call_id), load_settings(), NoModel()
    call = next(call for call in world.calls if call.call_id == call_id)
    before = CallFacts.model_validate(
        {
            **json.loads(call.model_dump_json()),
            "revision": 1,
            "needs": [{"number": 1, "statement": "help"}],
        }
    )
    speech = HeardSpeech(barge_in=False, nbest=answer.guesses)
    understood = await Conversation.for_call(ports, model, settings).hear(
        CallContext(call_id=call_id, client=Agent.CONVERSATION),
        before,
        slot,
        1,
        HeardReply(turn=1, events=(speech,)),
    )
    return understood.facts, bool(model.asked)


def forms(slot: Slot, facts: CallFacts) -> set[str]:
    """Each way a script may write the recorded value: the reference, or a person's ID."""
    if slot is Slot.EMPLOYEE_ID:
        found = facts.employee_number and facts.employee_number.value
    elif slot is Slot.LOCATION:
        found = facts.location and facts.location.value.building_id
    else:
        detail = getattr(facts.needs[0], slot.value)
        found = detail and detail.value
    if found is None:
        return set()
    ids = [e["employee_id"] for e in DATASET["employees"].values() if e["employee_number"] == found]
    return {plain(str(form)) for form in (found, *ids)}


async def missed(world: FakeWorld, slot: Slot) -> dict[tuple[str, int], object]:
    wrong = {}
    for answer in answers(slot):
        facts, _ = await facts_from(world, slot, answer)
        if not forms(slot, facts) & answer.accepted:
            wrong[answer.call_id, answer.ask] = (answer.guesses[0].text, forms(slot, facts))
    return wrong


@pytest.mark.parametrize("slot", CHECKED)
async def test_conversation_spoken_answers_become_the_accepted_facts(
    world: FakeWorld, slot: Slot
) -> None:
    wrong = await missed(world, slot)

    assert 1 - len(wrong) / len(answers(slot)) >= SMALLEST_SHARE_RIGHT.get(slot, 1), wrong


@pytest.mark.parametrize("slot", CHECKED)
async def test_conversation_misses_are_exactly_the_known_calls(
    world: FakeWorld, slot: Slot
) -> None:
    wrong = await missed(world, slot)

    assert {call_id for call_id, _ in wrong} == KNOWN_MISSES.get(slot, set()), wrong


@pytest.mark.parametrize("slot", CHECKED)
async def test_conversation_plain_answers_rarely_need_the_model(
    world: FakeWorld, slot: Slot
) -> None:
    asked = answers(slot)
    sent = [a.guesses[0].text for a in asked if (await facts_from(world, slot, a))[1]]

    assert len(sent) / len(asked) <= MOST_SENT_TO_THE_MODEL, sent
