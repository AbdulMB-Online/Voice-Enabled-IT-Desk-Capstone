"""Each turn is traced without a word of what either side said."""

import pytest
from pydantic import SecretStr
from support.gateway import NOTE, GuardedWorld, question, speech

from deskagent.contracts import (
    Agent,
    AskTurn,
    CallerEvent,
    ConfirmableWrite,
    HangupEvent,
    HoldTurn,
    KeypadEvent,
    NoInputEvent,
    OfferChannelTurn,
    ReplyKind,
    Slot,
    TurnTrace,
)
from deskagent.contracts.turns import AgentTurn


async def traced(
    turn: AgentTurn, *replies: CallerEvent, about: ConfirmableWrite | None = None
) -> list[object]:
    world = await GuardedWorld().started()
    world.answers(*replies)
    await world.ports(Agent.CONVERSATION).line.say(turn, about=about)
    events = await world.stores.trace_reads.events_for(world.call_id)
    return [event.detail for event in events]


@pytest.mark.parametrize(
    ("turn", "about", "act", "slot", "words"),
    [
        (AskTurn(say="Which site are you at?", slot=Slot.LOCATION), None, "ask", "location", 5),
        (HoldTurn(say="One moment."), None, "hold", None, 2),
        (question(NOTE), NOTE, "confirm", "action", 4),
        (
            OfferChannelTurn(
                say="Please key in your number.", channel="keypad", slot=Slot.EMPLOYEE_ID
            ),
            None,
            "offer_channel",
            "employee_id",
            5,
        ),
    ],
)
async def test_gateway_traces_what_kind_of_turn_it_was(
    turn: AgentTurn, about: ConfirmableWrite | None, act: str, slot: str | None, words: int
) -> None:
    assert await traced(turn, about=about) == [
        TurnTrace.model_validate({"act": act, "slot": slot, "words": words})
    ]


@pytest.mark.parametrize(
    ("reply", "kind"),
    [
        (speech("yes"), ReplyKind.SPEECH),
        (speech("wait", barge_in=True), ReplyKind.INTERRUPTION),
        (KeypadEvent(slot=Slot.EMPLOYEE_ID, digits=SecretStr("10001")), ReplyKind.KEYPAD),
        (NoInputEvent(), ReplyKind.SILENCE),
        (HangupEvent(), ReplyKind.HANGUP),
    ],
)
async def test_gateway_traces_what_kind_of_reply_came(reply: CallerEvent, kind: ReplyKind) -> None:
    [turn] = await traced(HoldTurn(say="One moment."), reply)

    assert turn.replies == (kind,)


async def test_gateway_keeps_every_word_out_of_the_trace() -> None:
    world = await GuardedWorld().started()
    world.answers(speech("my password is hunter2"))
    await world.ports(Agent.CONVERSATION).line.say(HoldTurn(say="Checking the wardrobe."))

    events = await world.stores.trace_reads.events_for(world.call_id)
    kept = "".join(event.model_dump_json() for event in events)
    assert not [word for word in ("hunter2", "password", "wardrobe") if word in kept]
