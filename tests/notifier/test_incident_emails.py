"""One email for each new incident, whatever ClickSend does (VOI-17)."""

import pytest
from support.clicksend import Fault
from support.notices import MESSAGE, OPENED, SENT_AT, WAITING
from support.notifier import FailingOutbox, NotifierWorld
from support.resilience import CTX, fails

from deskagent.adapters.memory import MemoryOutbox
from deskagent.contracts import IncidentRef
from deskagent.ports import EmailState, IncidentEmail, StoreUnavailable, TransportFailure
from deskagent.resilience.breaker import Request

SECOND = OPENED.model_copy(update={"reference": IncidentRef("INC-9002")})


async def test_new_incident_sends_one_email() -> None:
    world = NotifierWorld()

    email = await world.after(OPENED)

    assert (email.state, [sent.marker for sent in world.messages.emails]) == (
        EmailState.SENT,
        ["INC-9001/ab12cd34"],
    )


async def test_small_incident_sends_nothing() -> None:
    world = NotifierWorld()

    await world.after(OPENED.model_copy(update={"affected_count": 2}))

    assert world.messages.emails == []


async def test_incident_told_twice_sends_one_email() -> None:
    world = NotifierWorld()

    await world.after(OPENED, OPENED)

    assert len(world.messages.emails) == 1


async def test_call_does_not_wait_for_the_email() -> None:
    world = await NotifierWorld().started()

    await world.notifier.opened(OPENED)

    assert world.messages.tries == 0


@pytest.mark.parametrize("fault", [Fault.BUSY, Fault.LOST_UNSENT, Fault.SERVER_ERROR])
async def test_email_that_did_not_get_through_is_sent_again(fault: Fault) -> None:
    world = NotifierWorld()
    world.messages.faults.append(fault)

    email = await world.after()

    assert (email.state, len(world.messages.emails)) == (EmailState.SENT, 1)


async def test_email_that_was_sent_with_its_answer_lost_is_not_sent_again() -> None:
    world = NotifierWorld()
    world.messages.faults.append(Fault.LOST_SENT)

    email = await world.after()

    assert (email.state, len(world.messages.emails)) == (EmailState.SENT, 1)


async def test_email_turned_away_the_second_time_is_looked_for_again() -> None:
    """The first one did leave, and the history was slow to show it."""
    world = NotifierWorld()
    world.messages.late_looks = 1
    world.messages.faults.extend([Fault.LOST_SENT, Fault.BUSY])

    await world.after()

    assert len(world.messages.emails) == 1


async def test_email_turned_away_the_first_time_needs_no_look() -> None:
    world = NotifierWorld()
    world.messages.faults.append(Fault.BUSY)

    await world.after()

    assert world.messages.looks == 0


async def test_waits_between_tries_double_up_to_the_cap() -> None:
    world = NotifierWorld(backoff={"base_seconds": 1, "cap_seconds": 5})
    world.messages.faults.extend([Fault.BUSY] * 5)
    world.timer.waits.clear()

    await world.after()

    assert [high for _, high in world.chance.ranges] == [1, 2, 4, 5, 5]


async def test_lost_answer_is_looked_for_only_after_the_history_had_time_to_show_it() -> None:
    world = NotifierWorld(look_after_seconds=7)
    world.messages.faults.append(Fault.LOST_SENT)

    await world.after()

    assert 7 in world.timer.waits


def down(world: NotifierWorld, fault: Fault = Fault.LOST_UNSENT) -> NotifierWorld:
    """No email gets through. Text messages still do."""
    world.messages.always = fault
    return world


async def test_email_that_keeps_failing_is_replaced_by_the_banner_and_a_text() -> None:
    world = await down(NotifierWorld(finish_seconds=1000)).started()

    await world.notifier.opened(OPENED)
    await world.timer.sleep(60)

    assert (world.banner.shown, len(world.messages.texts)) == (["INC-9001"], 1)


async def test_text_that_fails_is_not_tried_again_and_the_email_still_is() -> None:
    world = NotifierWorld()
    world.messages.faults.extend([Fault.BUSY] * 3)
    world.messages.text_faults.append(Fault.REFUSED)

    email = await world.after()

    assert (email.state, email.texted, world.messages.texts) == (EmailState.SENT, True, [])


async def test_banner_that_cannot_be_shown_does_not_stop_the_text() -> None:
    world = NotifierWorld()
    world.banner.down = True
    world.messages.faults.extend([Fault.BUSY] * 3)

    email = await world.after()

    assert (email.banner_shown, len(world.messages.texts)) == (False, 1)


@pytest.mark.parametrize("fault", [Fault.REFUSED, Fault.BAD_KEY])
async def test_refused_email_is_not_tried_again_and_the_fallback_is_used(fault: Fault) -> None:
    world = down(NotifierWorld(), fault)

    email = await world.after()

    assert (email.state, world.messages.tries, email.banner_shown, email.texted) == (
        EmailState.REFUSED,
        1,
        True,
        True,
    )


async def test_lost_email_that_can_never_be_looked_for_is_left_for_a_person() -> None:
    world = NotifierWorld()
    world.messages.faults.extend([Fault.LOST_SENT, Fault.REFUSED])

    email = await world.after()

    assert (email.state, world.messages.tries, email.banner_shown) == (EmailState.UNSURE, 1, True)


async def test_broken_breaker_sends_nothing_and_uses_the_fallback_at_once() -> None:
    world = await down(NotifierWorld()).started()
    for _ in range(5):
        with pytest.raises(TransportFailure):
            await world.breaker.send(CTX, Request.ORDINARY, fails(TransportFailure))

    await world.notifier.opened(OPENED)
    await world.timer.sleep(0.5)

    assert (world.messages.tries, world.messages.looks, world.banner.shown) == (0, 0, ["INC-9001"])


async def test_email_gets_through_once_clicksend_is_back() -> None:
    world = await down(NotifierWorld(finish_seconds=1000)).started()
    await world.notifier.opened(OPENED)
    await world.timer.sleep(200)

    world.messages.always = None
    await world.notifier.finish()

    (email,) = await world.outbox.all()
    assert (email.state, len(world.messages.emails)) == (EmailState.SENT, 1)


async def test_email_that_never_left_gets_through_once_the_breaker_lets_a_look_through() -> None:
    world = await NotifierWorld(finish_seconds=1000).started()
    for _ in range(5):
        with pytest.raises(TransportFailure):
            await world.breaker.send(CTX, Request.ORDINARY, fails(TransportFailure))

    await world.notifier.opened(OPENED)
    await world.notifier.finish()

    (email,) = await world.outbox.all()
    assert (email.state, world.messages.looks) == (EmailState.SENT, 1)


async def test_email_that_never_left_needs_no_history_to_be_sent() -> None:
    """ClickSend answered the look, if only with a no, so it is back."""
    world = await NotifierWorld(finish_seconds=1000).started()
    for _ in range(5):
        with pytest.raises(TransportFailure):
            await world.breaker.send(CTX, Request.ORDINARY, fails(TransportFailure))
    await world.notifier.opened(OPENED)
    world.messages.faults.append(Fault.REFUSED)

    await world.notifier.finish()

    (email,) = await world.outbox.all()
    assert email.state is EmailState.SENT


async def test_email_that_never_left_is_sent_though_the_history_cannot_be_read() -> None:
    """Any answer to the look shows that ClickSend is back."""
    world = await NotifierWorld(finish_seconds=1000).started()
    world.messages.history_unreadable = True
    for _ in range(5):
        with pytest.raises(TransportFailure):
            await world.breaker.send(CTX, Request.ORDINARY, fails(TransportFailure))
    await world.notifier.opened(OPENED)

    await world.notifier.finish()

    (email,) = await world.outbox.all()
    assert email.state is EmailState.SENT


async def test_run_that_ends_waits_for_the_emails_only_so_long() -> None:
    world = down(NotifierWorld(finish_seconds=30, look_after_seconds=100))

    email = await world.after()

    assert (world.timer.elapsed(), email.state) == (30, EmailState.SENDING)


async def test_email_left_when_the_run_ends_is_replaced_by_the_fallback() -> None:
    world = down(NotifierWorld(finish_seconds=30, look_after_seconds=100))

    email = await world.after()

    assert (email.banner_shown, len(world.messages.texts)) == (True, 1)


def slow_text(world: NotifierWorld) -> NotifierWorld:
    """The email is refused at once, and the text is still leaving when the run's time is up."""
    world.messages.faults.append(Fault.REFUSED)
    world.messages.texting = lambda: world.timer.sleep(50)
    return world


async def test_text_that_is_leaving_when_the_run_ends_still_leaves_once() -> None:
    world = slow_text(NotifierWorld(finish_seconds=30))

    await world.after()

    assert len(world.messages.texts) == 1


async def test_text_that_fails_after_the_run_ended_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = slow_text(NotifierWorld(finish_seconds=30))
    world.messages.text_faults.append(Fault.REFUSED)

    await world.after()

    assert "the text message was not sent, MessageRefused" in caplog.text


async def test_recovered_run_sends_what_was_waiting() -> None:
    world = await NotifierWorld([WAITING]).started()

    await world.notifier.finish()

    assert len(world.messages.emails) == 1


@pytest.mark.parametrize(("left", "sent_now"), [(True, 0), (False, 1)])
async def test_recovered_run_looks_before_it_sends_what_may_have_left(
    left: bool, sent_now: int
) -> None:
    """The process died between sending the email and hearing that it was taken."""
    held = WAITING.model_copy(update={"state": EmailState.SENDING, "tried_at": SENT_AT})
    world = NotifierWorld([held])
    if left:
        world.messages.emails.append(MESSAGE.model_copy(update={"marker": "INC-9001/ab12cd34"}))
    await world.started()

    await world.notifier.finish()

    assert world.messages.tries == sent_now


async def test_recovered_run_gives_the_history_time_before_it_looks() -> None:
    """The process died a moment after the email left."""
    held = WAITING.model_copy(update={"state": EmailState.SENDING, "tried_at": SENT_AT})
    world = await NotifierWorld([held], look_after_seconds=5).started()
    await world.timer.sleep(4)
    world.messages.emails.append(MESSAGE.model_copy(update={"marker": "INC-9001/ab12cd34"}))

    await world.notifier.finish()

    assert world.messages.tries == 0


@pytest.mark.parametrize("state", [EmailState.SENT, EmailState.NOT_NEEDED])
async def test_recovered_run_leaves_a_finished_email_alone(state: EmailState) -> None:
    world = await NotifierWorld([WAITING.model_copy(update={"state": state})]).started()

    await world.notifier.finish()

    assert (world.messages.tries, world.messages.looks, world.banner.shown) == (0, 0, [])


@pytest.mark.parametrize("state", [EmailState.REFUSED, EmailState.UNSURE])
async def test_recovered_run_only_uses_the_fallback_for_an_email_that_was_given_up(
    state: EmailState,
) -> None:
    world = await NotifierWorld([WAITING.model_copy(update={"state": state})]).started()

    await world.notifier.finish()

    assert (world.messages.tries, world.messages.looks, len(world.messages.texts)) == (0, 0, 1)


async def test_recovered_run_does_not_repeat_a_fallback() -> None:
    held = WAITING.model_copy(
        update={"state": EmailState.REFUSED, "banner_shown": True, "texted": True}
    )
    world = await NotifierWorld([held]).started()

    await world.notifier.finish()

    assert (world.banner.shown, world.messages.texts) == ([], [])


async def test_email_is_not_sent_when_it_cannot_be_written_down_first() -> None:
    """After a crash nobody would know that it left, and it would be sent twice."""
    world = NotifierWorld()
    world.outbox = FailingOutbox()
    await world.started()
    with pytest.raises(StoreUnavailable):
        await world.notifier.opened(OPENED)

    await world.notifier.finish()

    assert (world.messages.tries, len(world.messages.texts)) == (0, 1)


class SentCannotBeKept(MemoryOutbox):
    async def update(self, email: IncidentEmail) -> None:
        await super().update(email)
        if email.state is EmailState.SENT:
            raise StoreUnavailable


async def test_email_that_was_sent_and_not_written_down_is_not_sent_again() -> None:
    world = NotifierWorld()
    world.outbox = SentCannotBeKept()

    await world.after()

    assert len(world.messages.emails) == 1


async def test_incident_before_the_run_has_a_folder_cannot_be_kept() -> None:
    with pytest.raises(StoreUnavailable):
        await NotifierWorld().notifier.opened(OPENED)


async def test_names_are_read_once_for_an_email_however_often_it_is_tried() -> None:
    world = down(NotifierWorld())

    await world.after()

    assert world.names_read == 1


async def test_bug_in_an_email_never_reaches_the_run() -> None:
    world = NotifierWorld()
    world.names_fail = True

    email = await world.after()

    assert email.state is EmailState.WAITING


async def test_bug_in_an_email_is_logged_by_its_kind_alone(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = NotifierWorld()
    world.names_fail = True

    await world.after()

    assert ("ValueError" in caplog.text, "a bug" in caplog.text) == (True, False)


async def test_stopped_run_leaves_nothing_running() -> None:
    world = await down(NotifierWorld()).started()
    await world.notifier.opened(OPENED)
    await world.timer.sleep(1)

    await world.notifier.stop()
    tries = world.messages.tries
    await world.timer.sleep(100)

    assert world.messages.tries == tries


async def test_stopped_run_lets_a_text_that_is_leaving_leave() -> None:
    """It is written down as sent, so a recovery would never try it again."""
    world = await slow_text(NotifierWorld()).started()
    await world.notifier.opened(OPENED)
    await world.timer.sleep(1)

    await world.notifier.stop()

    assert len(world.messages.texts) == 1


@pytest.mark.parametrize("real", [True, False])
async def test_recovered_run_leaves_an_email_of_the_other_kind_alone(real: bool) -> None:
    """The stand-in must not call a real email sent, and a pretend one must reach nobody."""
    held = WAITING.model_copy(update={"real": real})
    world = await NotifierWorld([held], real_messages=not real).started()

    await world.notifier.finish()

    assert await world.outbox.all() == (held,)


async def test_new_email_says_whether_it_is_a_real_one() -> None:
    assert (await NotifierWorld(real_messages=True).after()).real
