"""A live call over the fake service: the person's turns, the script's, and both yeses (VOI-12)."""

import asyncio

import pytest
from pydantic import SecretStr
from support.gateway import NOTE, STARTED, question, speech
from support.harness import context
from support.loader import load_world
from support.timing import ManualTimer
from support.world import small_dataset

from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import CallerReply, FakeCaller, FakeDesk, fake_ports
from deskagent.adapters.fake.voice import FakeVoice
from deskagent.adapters.live import LiveWords, Pace, live_ports
from deskagent.adapters.memory import MemoryStores
from deskagent.contracts import (
    ActionTarget,
    AskTurn,
    CallerEvent,
    CloseTurn,
    ConfirmableWrite,
    ConfirmActionTurn,
    EmployeeId,
    GroupId,
    HangupEvent,
    IncidentAction,
    IncidentRef,
    InformTurn,
    InstructTurn,
    KeypadEvent,
    NoInputEvent,
    RedactedText,
    ReplyTimeTrace,
    ReportAction,
    ServiceId,
    SiteId,
    Slot,
    TicketAction,
    TicketType,
)
from deskagent.observability.tracer import Tracer
from deskagent.ports import (
    ActionNotPermitted,
    Heard,
    PortError,
    SpeechLost,
    SpeechSwitched,
    TurnOutcomeUnknown,
)

APP_REPLIES = frozenset({"yes", "no", "thank", "you", "im", "still", "here", "hello", "app"})
WORDS = LiveWords("Service desk.", "Use the app?", APP_REPLIES, "One moment.", "Still checking.")
PACE = Pace(answer=8, step=40, holding=1, still_holding=6, repeats=2)
YES, NO = speech("yes go ahead"), speech("no thank you")
OVER_US = speech("hang on", barge_in=True)
ASK = AskTurn(say="Which workspace is it?", slot=Slot.RESOURCE)
WRITE = question(NOTE)
TEXT = RedactedText("The caller asked for this to be added.")


class LiveCall:
    """`script` is what the service's own caller says to each turn, and `person` what we hear."""

    def __init__(self, *person: Heard | Exception, script: tuple[CallerEvent, ...] = ()) -> None:
        self.context = context("CALL-APP")
        self.desk = FakeDesk(load_world(small_dataset()))
        self.desk.set_caller(self.context.call_id, "EMP-1001")
        self.scripted = FakeCaller(self.desk)
        for event in script:
            self.script(event)
        self.voice = FakeVoice(answers=list(person))
        self.timer = ManualTimer()
        self.never = asyncio.Event()
        self.timer.on_wait = lambda _: self.never.wait()  # no holding phrase unless asked for
        self.stores = MemoryStores().ports()
        self.ports, self.caller = live_ports(
            fake_ports(self.desk, self.scripted),
            self.voice,
            Tracer(self.stores.traces, FixedClock(STARTED)),
            self.timer,
            WORDS,
            PACE,
        )

    def script(self, event: CallerEvent, *, agrees: bool | None = None) -> None:
        agrees = event == YES if agrees is None else agrees
        reply = CallerReply(events=(event,), agrees=agrees)
        self.scripted.answers(self.context.call_id, reply)

    async def started(self) -> "LiveCall":
        self.desk.start_call(self.context.call_id)
        return self

    async def turn(self, turn: object) -> tuple[CallerEvent, ...]:
        return await self.caller.turn(self.context, turn)  # type: ignore[arg-type]

    async def write(self) -> None:
        await self.ports.ticket_writes.add_note(self.context, NOTE, TEXT)

    async def waits(self) -> list[ReplyTimeTrace]:
        events = await self.stores.trace_reads.events_for(self.context.call_id)
        return [e.detail for e in events if isinstance(e.detail, ReplyTimeTrace)]


def said(event: CallerEvent, began: float | None = None, stopped: float | None = None) -> Heard:
    return Heard((event,), began=began, stopped=stopped)


# The start


async def test_start_greets_and_gives_what_the_person_says() -> None:
    call = LiveCall(said(speech("huddle has no sound")))

    opened = await call.caller.start(call.context)

    assert (opened.events, [asked.words for asked in call.voice.asked]) == (
        (speech("huddle has no sound"),),
        [WORDS.greeting],
    )


async def test_start_keeps_the_session_the_service_gave() -> None:
    call = LiveCall(said(YES))

    opened = await call.caller.start(call.context)

    assert opened.session is not None and opened.session.employee_id == "EMP-1001"


async def test_start_repeats_the_greeting_once_and_then_offers_the_app() -> None:
    call = LiveCall()

    opened = await call.caller.start(call.context)

    assert (opened.events, [asked.words for asked in call.voice.asked]) == (
        (NoInputEvent(),),
        [WORDS.greeting, WORDS.greeting, WORDS.app_offer],
    )


GREETINGS = [WORDS.greeting, WORDS.greeting, WORDS.app_offer]
SILENT = said(NoInputEvent())


@pytest.mark.parametrize("accepted", ["yes please", "yes", "yes please the app"])
async def test_start_takes_a_yes_to_the_app_as_the_end_of_the_call(accepted: str) -> None:
    call = LiveCall(SILENT, SILENT, said(speech(accepted)))

    opened = await call.caller.start(call.context)

    assert (opened.events, [asked.words for asked in call.voice.asked]) == (
        (NoInputEvent(),),
        GREETINGS,
    )


@pytest.mark.parametrize(
    "reply",
    [NO, speech("no im still here"), speech("hello"), speech("yes", barge_in=True)],
)
async def test_start_greets_a_caller_who_only_answered_the_offer_again(reply: CallerEvent) -> None:
    call = LiveCall(SILENT, SILENT, said(reply), said(speech("huddle has no sound")))

    opened = await call.caller.start(call.context)

    assert (opened.events, [asked.words for asked in call.voice.asked]) == (
        (speech("huddle has no sound"),),
        [*GREETINGS, WORDS.greeting],
    )


@pytest.mark.parametrize(
    "events",
    [
        (speech("no huddle has no sound"),),
        (speech("yes and huddle has no sound"),),
        (HangupEvent(),),
        (speech("no"), HangupEvent()),
    ],
)
async def test_start_keeps_anything_else_said_to_the_offer(
    events: tuple[CallerEvent, ...],
) -> None:
    call = LiveCall(SILENT, SILENT, Heard(events))

    opened = await call.caller.start(call.context)

    assert (opened.events, [asked.words for asked in call.voice.asked]) == (events, GREETINGS)


# A turn


async def test_turn_goes_to_the_service_and_its_reply_goes_no_further() -> None:
    call = await LiveCall(said(speech("larch field")), script=(speech("elm grove"),)).started()

    events = await call.turn(ASK)

    assert (events, [turn for _, turn in call.scripted.turns]) == ((speech("larch field"),), [ASK])


@pytest.mark.parametrize(
    ("turn", "patience"),
    [
        (ASK, PACE.answer),
        (WRITE, PACE.answer),
        (InformTurn(say="That is done."), None),
        (InstructTurn(say="Sign out and in.", article_id="KB-1", step=1), PACE.step),
    ],
)
async def test_turn_waits_as_long_as_its_question_needs(
    turn: object, patience: float | None
) -> None:
    call = await LiveCall(said(YES), script=(NO,)).started()

    await call.turn(turn)

    assert call.voice.asked[0].patience == patience


@pytest.mark.parametrize(
    ("slot", "keypad"), [(Slot.TICKET_REF, Slot.TICKET_REF), (Slot.RESOURCE, None)]
)
async def test_turn_takes_digits_only_for_a_number(slot: Slot, keypad: Slot | None) -> None:
    typed = KeypadEvent(slot=Slot.TICKET_REF, digits=SecretStr("1001"))
    call = await LiveCall(said(typed), script=(NO,)).started()

    await call.turn(AskTurn(say="Which one?", slot=slot))

    assert call.voice.asked[0].keypad == keypad


async def test_turn_that_did_not_reach_the_service_is_not_spoken() -> None:
    call = await LiveCall(said(YES)).started()
    call.desk.end_call(call.context.call_id)

    with pytest.raises(PortError):
        await call.turn(ASK)

    assert call.voice.asked == []


# Both yeses


async def test_write_the_service_agreed_to_is_made() -> None:
    call = await LiveCall(said(YES), script=(YES,)).started()
    await call.turn(WRITE)

    await call.write()

    assert [write.confirmed for write in call.desk.writes] == [True]


@pytest.mark.parametrize("scripted", [NO, speech("hang on thats a different one"), NoInputEvent()])
async def test_write_the_service_did_not_agree_to_never_leaves(scripted: CallerEvent) -> None:
    call = await LiveCall(said(YES), script=(scripted,)).started()
    await call.turn(WRITE)

    with pytest.raises(ActionNotPermitted):
        await call.write()

    assert call.desk.writes == []


TICKET = TicketAction(
    type=TicketType.INCIDENT,
    requester_id=EmployeeId("EMP-1001"),
    subject_id=ServiceId("SVC-1"),
    assignee_group=GroupId("GRP-ONE"),
)
INCIDENT = IncidentAction(service_id=ServiceId("SVC-1"), site_id=SiteId("SITE-1"), affected_count=3)
REPORT = ReportAction(incident_ref=IncidentRef("INC-100"), affected_count=3)


@pytest.mark.parametrize(
    ("port", "method", "action"),
    [
        ("ticket_writes", "add_note", NOTE),
        ("ticket_writes", "create_ticket", TICKET),
        ("incident_writes", "open_incident", INCIDENT),
        ("incident_writes", "add_report", REPORT),
    ],
)
async def test_write_nobody_was_asked_about_never_leaves(
    port: str, method: str, action: ConfirmableWrite
) -> None:
    call = await LiveCall().started()

    with pytest.raises(ActionNotPermitted):
        await getattr(getattr(call.ports, port), method)(call.context, action, TEXT)

    assert call.desk.writes == []


async def test_write_the_script_talked_over_is_asked_of_the_service_once_more() -> None:
    call = await LiveCall(said(YES), script=(OVER_US, YES)).started()
    await call.turn(WRITE)

    await call.write()

    assert (len(call.scripted.turns), len(call.voice.asked), len(call.desk.writes)) == (2, 1, 1)


async def test_write_the_script_keeps_talking_over_never_leaves() -> None:
    call = await LiveCall(said(YES), script=(OVER_US, OVER_US, YES)).started()
    await call.turn(WRITE)

    with pytest.raises(ActionNotPermitted):
        await call.write()


async def test_write_to_another_target_is_not_covered_by_the_yes() -> None:
    other = ActionTarget(action=NOTE.confirm_action, target="IT-1002")
    call = await LiveCall(said(YES), script=(YES,)).started()
    await call.turn(ConfirmActionTurn(say="Shall I?", value=other))

    with pytest.raises(ActionNotPermitted):
        await call.write()


async def test_asking_again_takes_back_the_services_earlier_yes() -> None:
    call = await LiveCall(said(YES), said(YES), script=(YES, NO)).started()
    await call.turn(WRITE)
    await call.turn(WRITE)

    with pytest.raises(ActionNotPermitted):
        await call.write()


# Another vendor takes over


async def test_question_cut_off_by_a_switch_is_asked_whole_again() -> None:
    call = await LiveCall(SpeechSwitched(), said(YES), script=(NO,)).started()

    events = await call.turn(ASK)

    assert (events, [asked.words for asked in call.voice.asked]) == ((YES,), [ASK.say] * 2)


async def test_write_question_cut_off_by_a_switch_is_sent_to_the_service_again() -> None:
    call = await LiveCall(SpeechSwitched(), said(YES), script=(YES, NO)).started()
    await call.turn(WRITE)

    with pytest.raises(ActionNotPermitted):
        await call.write()

    assert len(call.scripted.turns) == 2


async def test_other_question_cut_off_by_a_switch_is_sent_to_the_service_once() -> None:
    call = await LiveCall(SpeechSwitched(), said(YES), script=(NO,)).started()

    await call.turn(ASK)

    assert len(call.scripted.turns) == 1


async def test_switch_after_the_yes_means_it_has_to_be_given_again() -> None:
    call = await LiveCall(said(YES), script=(YES,)).started()
    await call.turn(WRITE)
    call.voice.switch()

    assert call.caller.has_spoken(call.context)


async def test_question_answered_since_the_switch_settles_it() -> None:
    call = await LiveCall(SpeechSwitched(), said(YES), script=(YES, YES)).started()

    await call.turn(WRITE)

    assert not call.caller.has_spoken(call.context)


async def test_only_telling_the_caller_something_does_not_settle_a_switch() -> None:
    call = await LiveCall(said(YES), script=(YES, NO)).started()
    await call.turn(WRITE)
    call.voice.switch()

    await call.turn(InformTurn(say="One thing first."))

    assert call.caller.has_spoken(call.context)


async def test_question_cut_off_again_and_again_is_lost_speech() -> None:
    call = await LiveCall(*[SpeechSwitched()] * 5, script=(NO,)).started()

    with pytest.raises(SpeechLost):
        await call.turn(ASK)

    assert (len(call.voice.asked), call.voice.apologies) == (3, 1)


async def test_write_question_cut_off_for_good_is_not_sent_to_the_service_again() -> None:
    call = await LiveCall(*[SpeechSwitched()] * 5, script=(YES,) * 5).started()

    with pytest.raises(SpeechLost):
        await call.turn(WRITE)

    assert len(call.scripted.turns) == 3


async def test_each_question_may_be_cut_off_as_often_as_the_first() -> None:
    twice = (SpeechSwitched(), SpeechSwitched(), said(YES))
    call = await LiveCall(*twice, *twice, script=(NO, NO)).started()
    await call.turn(ASK)

    assert await call.turn(ASK) == (YES,)


# No vendor is left


async def lost() -> LiveCall:
    call = await LiveCall(SpeechLost(), script=(YES, NO)).started()
    with pytest.raises(SpeechLost):
        await call.turn(WRITE)
    return call


async def test_speech_lost_plays_the_saved_clip_once() -> None:
    call = await lost()

    with pytest.raises(SpeechLost):
        await call.turn(ASK)

    assert (call.voice.apologies, len(call.voice.asked)) == (1, 1)


async def test_speech_lost_after_a_yes_stops_its_write() -> None:
    call = await LiveCall(said(YES), script=(YES,)).started()
    await call.turn(WRITE)
    call.voice.lose()

    assert call.caller.has_spoken(call.context)


async def test_speech_lost_stops_every_write_still_to_come() -> None:
    call = await lost()

    assert call.caller.has_spoken(call.context)


async def test_speech_lost_still_closes_the_call_without_speaking() -> None:
    call = await LiveCall(SpeechLost(), script=(YES, HangupEvent())).started()
    with pytest.raises(SpeechLost):
        await call.turn(WRITE)

    await call.turn(CloseTurn(say="Goodbye."))

    assert (call.voice.closed, call.desk.state(call.context.call_id).ended) == ([None], True)


def test_speech_lost_is_an_answer_that_never_came() -> None:
    """So a call that loses speech while it starts is still settled and handed off."""
    assert issubclass(SpeechLost, TurnOutcomeUnknown)


# Late speech


async def test_late_speech_is_reported_and_then_given_back() -> None:
    call = await LiveCall(said(YES), script=(YES, YES)).started()
    await call.turn(WRITE)
    call.voice.speaks_late(OVER_US)

    spoken = call.caller.has_spoken(call.context)

    assert (spoken, await call.turn(WRITE)) == (True, (OVER_US,))


TOLD = InformTurn(say="Your reference is IT-1001.")


async def test_told_words_that_late_speech_kept_back_are_said_after_it() -> None:
    call = await LiveCall(script=(NO,)).started()
    call.voice.speaks_late(OVER_US)

    events = await call.turn(TOLD)

    assert (events, [asked.words for asked in call.voice.asked], len(call.scripted.turns)) == (
        (OVER_US,),
        [TOLD.say],
        1,
    )


async def test_told_words_are_said_again_only_once() -> None:
    unsaid = Heard((OVER_US,), unsaid=True)
    call = await LiveCall(unsaid, unsaid, unsaid, script=(NO,)).started()

    events = await call.turn(TOLD)

    assert (events, len(call.voice.asked)) == ((OVER_US, OVER_US), 2)


async def test_told_words_the_caller_talked_over_are_not_said_again() -> None:
    call = await LiveCall(said(OVER_US), script=(NO,)).started()

    await call.turn(TOLD)

    assert len(call.voice.asked) == 1


async def test_told_words_are_not_said_again_to_a_caller_who_left() -> None:
    call = await LiveCall(Heard((OVER_US, HangupEvent()), unsaid=True), script=(NO,)).started()

    events = await call.turn(TOLD)

    assert (events, len(call.voice.asked)) == ((OVER_US, HangupEvent()), 1)


async def test_hang_up_while_told_words_are_said_again_is_reported() -> None:
    unsaid = Heard((OVER_US,), unsaid=True)
    call = await LiveCall(unsaid, said(HangupEvent()), script=(NO,)).started()

    assert await call.turn(TOLD) == (OVER_US, HangupEvent())


async def test_question_that_late_speech_kept_back_is_left_to_the_agents() -> None:
    call = await LiveCall(script=(NO,)).started()
    call.voice.speaks_late(OVER_US)

    await call.turn(ASK)

    assert call.voice.asked == []


# Holding phrases and the wait


async def after_a_wait(call: LiveCall, waits: int) -> LiveCall:
    """The next turn comes after this many of the holding phrases' pauses are over."""
    left = [None] * waits

    async def wait(_: float) -> None:
        if not left:
            await call.never.wait()
        left.pop()

    call.timer.on_wait = wait
    await call.turn(ASK)
    for _ in range(10):
        await asyncio.sleep(0)
    return call


@pytest.mark.parametrize(
    ("waits", "phrases"),
    [(0, []), (1, [WORDS.holding]), (2, [WORDS.holding, WORDS.still_holding])],
)
async def test_a_long_wait_is_filled(waits: int, phrases: list[str]) -> None:
    call = await LiveCall(said(YES), script=(NO,)).started()

    await after_a_wait(call, waits)

    assert call.voice.filled == phrases


async def test_nothing_is_said_over_a_caller_who_has_begun_to_speak() -> None:
    call = await LiveCall(said(YES), script=(NO,)).started()
    call.timer.on_wait = None
    turn = call.turn(ASK)
    await turn
    call.voice.speaks_late(OVER_US)

    await asyncio.sleep(0)

    assert call.voice.filled == []


async def test_nothing_is_said_after_the_caller_hung_up() -> None:
    call = await LiveCall(said(HangupEvent()), script=(NO,)).started()

    await after_a_wait(call, 2)

    assert call.voice.filled == []


async def test_a_holding_phrase_is_not_a_turn() -> None:
    call = await LiveCall(said(YES), script=(NO,)).started()

    await after_a_wait(call, 1)

    assert len(call.scripted.turns) == 1


async def test_the_wait_is_measured_to_the_real_reply() -> None:
    first, second = said(YES, began=1.0, stopped=4.0), said(YES, began=6.5, stopped=9.0)
    call = await LiveCall(first, second, script=(NO, NO)).started()
    call.voice.fills_at = 5.0
    await after_a_wait(call, 1)

    await call.turn(ASK)

    assert await call.waits() == [ReplyTimeTrace(reply_ms=2500, holding_ms=1000)]


async def test_a_silent_caller_waited_for_nothing() -> None:
    call = await LiveCall(
        said(NoInputEvent(), began=1.0), said(YES, began=9.0), script=(NO, NO)
    ).started()
    await call.turn(ASK)
    await call.turn(ASK)

    assert await call.waits() == []


# The end, and names


async def test_leaving_closes_a_call_the_caller_hung_up_on() -> None:
    call = LiveCall(said(HangupEvent()), script=(HangupEvent(),))
    await call.caller.start(call.context)

    await call.caller.leave(call.context)

    assert call.desk.state(call.context.call_id).ended


async def test_leaving_never_closes_a_call_somebody_else_started() -> None:
    call = await LiveCall(script=(HangupEvent(),)).started()

    await call.caller.leave(call.context)

    assert (call.desk.state(call.context.call_id).ended, call.voice.closed) == (False, [None])


async def test_leaving_a_closed_call_is_harmless() -> None:
    call = await LiveCall(script=(HangupEvent(),)).started()
    await call.turn(CloseTurn(say="Goodbye."))

    await call.caller.leave(call.context)

    assert call.voice.closed == ["Goodbye.", None]


async def test_names_the_desk_looks_up_are_expected() -> None:
    call = LiveCall()

    await call.ports.catalog.search_resources(call.context, "Larch Field")

    assert "Larch Field" in call.voice.names


async def test_buildings_are_expected_with_their_sites() -> None:
    call = LiveCall()
    sites = await call.ports.catalog.sites(call.context)

    assert set(call.voice.names) == {
        *(site.name for site in sites),
        *(building.name for site in sites for building in site.buildings),
    }
