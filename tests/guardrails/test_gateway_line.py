"""What the desk says is checked before it is spoken, and what it hears before anyone sees it."""

import asyncio
from dataclasses import replace

import pytest
from pydantic import SecretStr
from support.gateway import NOTE, GuardedWorld, blocked, question, speech
from support.world import ANA

from deskagent.adapters.fake import FakeCaller
from deskagent.contracts import (
    Agent,
    AgentTurn,
    ArticleId,
    AskTurn,
    BlockReason,
    CallContext,
    CallerEvent,
    CallStart,
    Channel,
    CloseTurn,
    ConfirmDetailTurn,
    DetailStatus,
    EmployeeId,
    EmployeeNumber,
    HangupEvent,
    HeardKeypad,
    HeardSpeech,
    InformTurn,
    InstructTurn,
    KeypadEvent,
    NoInputEvent,
    NoteAction,
    Slot,
    TicketRef,
)
from deskagent.guardrails.caller_screen import WITHHELD
from deskagent.ports import (
    GuardedLine,
    GuardedLookup,
    ServiceUnreachable,
    TurnOutcomeUnknown,
)

OTHERS_NOTE = NoteAction(ticket_ref=TicketRef("IT-1002"))


def line(world: GuardedWorld) -> GuardedLine:
    return world.ports(Agent.CONVERSATION).line


def lookup(world: GuardedWorld) -> GuardedLookup:
    return world.ports(Agent.CONVERSATION).lookup


def spoken(world: GuardedWorld) -> list[AgentTurn]:
    return [turn for _, turn in world.caller.turns]


def read_back(slot: Slot, value: str) -> ConfirmDetailTurn:
    return ConfirmDetailTurn(say=f"Is that {value}?", slot=slot, value=value)


async def test_the_opening_says_who_is_signed_in() -> None:
    world = GuardedWorld()

    opening = await world.ports(Agent.ORCHESTRATOR).line.start()

    assert (opening.signed_in, opening.channel) == (EmployeeId(ANA), Channel.APP)


async def test_a_call_starts_only_once() -> None:
    world = await GuardedWorld().started()

    reason = await blocked(world.ports(Agent.ORCHESTRATOR).line.start())

    assert (reason, len(world.desk.requests)) == (BlockReason.ALREADY_STARTED, 1)


class LostStart(FakeCaller):
    error: Exception

    async def start(self, context: CallContext) -> CallStart:
        await super().start(context)
        raise self.error


@pytest.mark.parametrize(
    ("error", "expected"),
    [(ServiceUnreachable(), ServiceUnreachable), (TurnOutcomeUnknown(), BlockReason)],
)
async def test_a_call_starts_again_only_if_the_first_start_never_left(
    error: Exception, expected: type
) -> None:
    world = GuardedWorld()
    caller = LostStart(world.desk)
    caller.error = error
    world.service = replace(world.service, caller=caller)
    world.connect()
    start = world.ports(Agent.ORCHESTRATOR).line.start
    with pytest.raises(type(error)):
        await start()

    try:
        second: object = await blocked(start())
    except ServiceUnreachable as again:
        second = again

    assert isinstance(second, expected)


async def test_turns_are_numbered_from_one() -> None:
    world = await GuardedWorld().started()
    world.answers(speech("ok"))
    world.answers(speech("ok"))

    replies = [await line(world).say(InformTurn(say="One moment.")) for _ in range(2)]

    assert [reply.turn for reply in replies] == [1, 2]


async def test_what_the_caller_said_arrives_without_the_credential() -> None:
    world = await GuardedWorld().started()
    world.answers(speech("my password is bluebird"))

    reply = await line(world).say(InformTurn(say="How can I help?"))

    assert isinstance(reply.events[0], HeardSpeech)
    assert reply.events[0].nbest[0].text == f"my password is {WITHHELD}"


@pytest.mark.parametrize(
    "again", [speech("bluebird"), KeypadEvent(slot=Slot.EMPLOYEE_ID, digits=SecretStr("4829"))]
)
async def test_a_credential_given_again_on_its_own_is_withheld(again: CallerEvent) -> None:
    world = await GuardedWorld().started()
    world.answers(speech("my code is 4829"), speech("my password is bluebird"))
    world.answers(again)
    await line(world).say(InformTurn(say="How can I help?"))

    reply = await line(world).say(InformTurn(say="Go on."))

    heard = reply.events[0]
    text = heard.digits if isinstance(heard, HeardKeypad) else heard.nbest[0].text  # type: ignore[union-attr]
    assert text == WITHHELD


@pytest.mark.parametrize("event", [NoInputEvent(), HangupEvent()])
async def test_silence_and_a_hang_up_arrive_as_they_are(event: CallerEvent) -> None:
    world = await GuardedWorld().started()
    world.answers(event)

    reply = await line(world).say(InformTurn(say="How can I help?"))

    assert reply.events == (event,)


async def test_a_credential_in_the_opening_is_never_said_back() -> None:
    world = GuardedWorld()
    world.caller.opens_with(world.call_id, speech("my password is bluebird"))
    await world.started()

    reason = await blocked(line(world).say(InformTurn(say="Is bluebird your workspace?")))

    assert (reason, spoken(world)) == (BlockReason.SUSPECTED_SECRET, [])


async def test_a_number_nobody_gave_is_never_spoken() -> None:
    world = await GuardedWorld().started()

    reason = await blocked(line(world).say(InformTurn(say="It affects 25 people.")))

    assert (reason, spoken(world)) == (BlockReason.UNKNOWN_NUMBER, [])


async def test_a_confirmed_count_may_be_spoken() -> None:
    world = await GuardedWorld().started()
    await world.facts(people=25)
    world.answers(speech("ok"))

    await line(world).say(InformTurn(say="It affects 25 people."))

    assert spoken(world) == [InformTurn(say="It affects 25 people.")]


async def test_a_count_only_heard_may_not_be_spoken() -> None:
    world = await GuardedWorld().started()
    await world.facts(people=25, status=DetailStatus.HEARD)

    reason = await blocked(line(world).say(InformTurn(say="It affects 25 people.")))

    assert reason == BlockReason.UNKNOWN_NUMBER


async def test_a_code_the_caller_mentioned_is_suspected_without_a_password_phrase() -> None:
    world = GuardedWorld()
    world.caller.opens_with(world.call_id, speech("4829 is my code"))
    await world.started()

    reason = await blocked(line(world).say(InformTurn(say="Did you say 4829?")))

    assert reason == BlockReason.SUSPECTED_SECRET


async def test_a_suspected_code_is_never_allowed_as_a_read_back() -> None:
    world = GuardedWorld()
    world.caller.opens_with(world.call_id, speech("my code is 4829"))
    await world.started()

    assert await blocked(lookup(world).may_read_back(Slot.SCOPE, "4829")) == (
        BlockReason.SUSPECTED_SECRET
    )


async def test_a_number_from_a_record_this_call_read_may_be_spoken() -> None:
    world = await GuardedWorld().started()
    triage = world.ports(Agent.TRIAGE)
    await triage.tickets.ticket(world.context(Agent.TRIAGE), TicketRef("IT-1001"))
    world.answers(speech("ok"))
    turn = InformTurn(say="IT-1001 is waiting for its owner.")

    await line(world).say(turn)

    assert spoken(world) == [turn]


async def test_an_employee_number_from_a_record_may_not_be_spoken() -> None:
    world = await GuardedWorld().started()
    identity = world.ports(Agent.IDENTITY)
    await identity.directory.find_by_number(world.context(Agent.IDENTITY), EmployeeNumber("E10003"))

    reason = await blocked(line(world).say(InformTurn(say="Cleo is E10003.")))

    assert reason == BlockReason.UNKNOWN_NUMBER


async def test_a_number_in_policy_text_is_not_a_source() -> None:
    world = await GuardedWorld().started()
    await world.ports(Agent.TRIAGE).policy.policies(world.context(Agent.TRIAGE))

    assert await blocked(line(world).say(InformTurn(say="It takes 2026 days."))) == (
        BlockReason.UNKNOWN_NUMBER
    )


async def test_a_number_in_the_named_template_may_be_spoken() -> None:
    world = await GuardedWorld().started()
    world.answers(speech("ok"))
    turn = InformTurn(say="Approval takes 2 working days.")

    await line(world).say(turn, template="two_days")

    assert spoken(world) == [turn]


async def test_a_template_nobody_approved_is_a_mistake_in_the_code() -> None:
    world = await GuardedWorld().started()

    with pytest.raises(ValueError, match="no approved template"):
        await line(world).say(InformTurn(say="Hello."), template="made_up")


async def test_the_plain_words_are_spoken_when_the_first_are_blocked() -> None:
    world = await GuardedWorld().started()
    world.answers(speech("ok"))

    await line(world).say(InformTurn(say="It affects 25 people."), plain="It is a known issue.")

    assert spoken(world) == [InformTurn(say="It is a known issue.")]


async def test_the_first_block_is_traced_even_when_the_plain_words_pass() -> None:
    world = await GuardedWorld().started()
    world.answers(speech("ok"))

    await line(world).say(InformTurn(say="It affects 25 people."), plain="It is a known issue.")

    assert await world.blocks() == [(Agent.CONVERSATION, "speak", "unknown_number")]


async def test_the_plain_words_are_checked_too() -> None:
    world = await GuardedWorld().started()

    reason = await blocked(
        line(world).say(InformTurn(say="It affects 25."), plain="It affects 26.")
    )

    assert (reason, spoken(world)) == (BlockReason.UNKNOWN_NUMBER, [])


async def test_a_step_needs_an_article_this_call_has_read() -> None:
    world = await GuardedWorld().started()
    turn = InstructTurn(say="Sign out and back in.", article_id=ArticleId("KB-1"), step=1)

    assert await blocked(line(world).say(turn)) == BlockReason.UNKNOWN_NUMBER


# Read-backs


@pytest.mark.parametrize(
    ("slot", "value"),
    [
        (Slot.EMPLOYEE_ID, "E10002"),
        (Slot.PRINCIPAL, "E10002"),
        (Slot.TICKET_REF, "IT-1001"),
        (Slot.SCOPE, "25"),
        (Slot.DEADLINE, "14:30"),
    ],
)
async def test_a_detail_that_checks_out_may_be_read_back(slot: Slot, value: str) -> None:
    world = await GuardedWorld().started()
    world.answers(speech("yes"))

    allowed = await lookup(world).may_read_back(slot, value)
    await line(world).say(read_back(slot, value))

    assert allowed


@pytest.mark.parametrize(
    ("slot", "value"),
    [
        (Slot.EMPLOYEE_ID, "E99999"),
        (Slot.TICKET_REF, "IT-1002"),  # exists, and is Cleo's
        (Slot.TICKET_REF, "IT-9999"),  # does not exist
        (Slot.TICKET_REF, ""),
        (Slot.SCOPE, "0"),
        (Slot.SCOPE, "many"),
        (Slot.DEADLINE, "25:00"),
        (Slot.RESOURCE, "Larch 7"),
    ],
)
async def test_a_detail_that_does_not_check_out_gets_the_same_no(slot: Slot, value: str) -> None:
    world = await GuardedWorld().started()

    allowed = await lookup(world).may_read_back(slot, value)

    assert (allowed, world.desk.violations) == (False, [])


async def test_a_detail_that_does_not_check_out_cannot_be_read_back() -> None:
    world = await GuardedWorld().started()
    await lookup(world).may_read_back(Slot.TICKET_REF, "IT-1002")

    reason = await blocked(line(world).say(read_back(Slot.TICKET_REF, "IT-1002")))

    assert (reason, spoken(world)) == (BlockReason.UNKNOWN_NUMBER, [])


@pytest.mark.parametrize("ref", ["IT-1001", "IT-1002", "IT-9999"])
async def test_no_ticket_is_looked_up_for_a_caller_who_is_not_verified(ref: str) -> None:
    world = await GuardedWorld("CALL-PUSH").started()
    world.desk.requests.clear()

    reason = await blocked(lookup(world).may_read_back(Slot.TICKET_REF, ref))

    assert (reason, world.desk.requests) == (BlockReason.NOT_VERIFIED, [])


async def test_a_read_back_is_only_for_that_detail() -> None:
    world = await GuardedWorld().started()
    await lookup(world).may_read_back(Slot.EMPLOYEE_ID, "E10002")

    assert await blocked(line(world).say(read_back(Slot.TICKET_REF, "E10002"))) == (
        BlockReason.UNKNOWN_NUMBER
    )


# Asking about a write


async def test_a_confirmation_question_must_say_which_write_it_is_about() -> None:
    world = await GuardedWorld().started()

    reason = await blocked(line(world).say(question(NOTE)))

    assert (reason, spoken(world)) == (BlockReason.WRONG_QUESTION, [])


async def test_only_a_confirmation_question_can_be_about_a_write() -> None:
    world = await GuardedWorld().started()
    turn = AskTurn(say="Shall I do that?", slot=Slot.SYMPTOM)

    assert await blocked(line(world).say(turn, about=NOTE)) == BlockReason.WRONG_QUESTION


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ("CALL-APP", BlockReason.UNKNOWN_NUMBER),
        # Ben's own ID ends in the same digits as the other ticket, so they are not unknown.
        ("CALL-DELEGATE", BlockReason.WRONG_QUESTION),
    ],
)
async def test_a_question_that_names_another_target_is_never_spoken(
    call: str, expected: BlockReason
) -> None:
    world = await GuardedWorld(call).started()
    ours = NoteAction(ticket_ref=TicketRef("IT-1001"))

    reason = await blocked(line(world).say(question(OTHERS_NOTE), about=ours))

    assert (reason, spoken(world)) == (expected, [])


async def test_the_desk_never_asks_about_a_write_the_caller_may_not_make() -> None:
    world = await GuardedWorld().started()

    reason = await blocked(line(world).say(question(OTHERS_NOTE), about=OTHERS_NOTE))

    assert (reason, spoken(world)) == (BlockReason.NOT_AUTHORIZED, [])


class SlowCaller(FakeCaller):
    """Lets other tasks run while the caller is speaking."""

    speaking = 0
    most = 0

    async def turn(self, context: CallContext, turn: AgentTurn) -> tuple[CallerEvent, ...]:
        self.speaking += 1
        self.most = max(self.most, self.speaking)
        await asyncio.sleep(0)
        self.speaking -= 1
        return await super().turn(context, turn)


async def test_two_turns_are_never_on_the_line_together() -> None:
    world = GuardedWorld()
    slow = SlowCaller(world.desk)
    world.caller, world.service = slow, replace(world.service, caller=slow)
    world.connect()
    await world.started()
    world.answers(speech("ok"))
    world.answers(speech("ok"))

    await asyncio.gather(*(line(world).say(InformTurn(say="Hello.")) for _ in range(2)))

    assert slow.most == 1


async def test_a_secret_on_one_call_does_not_affect_another() -> None:
    world = GuardedWorld()
    world.caller.opens_with(world.call_id, speech("my password is bluebird"))
    await world.started()
    world.call_id = type(world.call_id)("CALL-PUSH")
    world.call = world.gateway.open(world.call_id)
    await world.started()
    world.answers(speech("ok"))

    await line(world).say(CloseTurn(say="Goodbye, bluebird."))

    assert len(spoken(world)) == 1
