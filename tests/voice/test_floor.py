"""Turn-taking on a live call: overlaps, noises, pauses, digits and vendors that fail (VOI-12)."""

import asyncio
from collections.abc import Awaitable, Callable

import pytest
from pydantic import SecretStr
from support.virtual_time import run

from deskagent.adapters.voice.floor import Floor, FloorPace
from deskagent.contracts import (
    CallerEvent,
    HangupEvent,
    Hypothesis,
    KeypadEvent,
    NoInputEvent,
    Slot,
    SpeechEvent,
)
from deskagent.ports import Heard, SpeechLost, SpeechSwitched

PACE = FloorPace(
    pause=0.3,
    number_pause=1.2,
    first_sound=5,
    no_words=1.5,
    last_words=6,
    playout=0.1,
    recognizer_lag=0.5,
    longest=60,
)
UNSETTLED = 0.3
VAD = "vad"
QUESTION = "Shall I do that?"
SECONDS = 2.0  # that our words take to say, after a tenth of a second
Act = Callable[[], None]


class Call:
    """A caller who does things at set times, and a mouth that speaks for two seconds."""

    def __init__(self) -> None:
        self.floor = Floor(self, PACE, UNSETTLED)
        self.said: list[str] = []
        self.stops = 0
        self.failures = 0
        self.mute = False
        self.replaced = False  # whether another vendor takes over when one fails
        self._speaking: list[asyncio.TimerHandle] = []

    async def say(self, words: str) -> None:
        self.said.append(words)
        if not self.mute:
            self._speaking = [
                self.at(0.1, self.floor.words_began),
                self.at(0.1 + SECONDS, lambda: self.floor.words_ended(whole=True)),
            ]

    async def stop(self) -> None:
        self.stops += 1
        for handle in self._speaking:
            handle.cancel()

    async def failed(self) -> None:
        self.failures += 1
        self.floor.broke() if self.replaced else self.floor.lost()

    def at(self, seconds: float, act: Act) -> asyncio.TimerHandle:
        return asyncio.get_running_loop().call_later(seconds, act)

    def speaks(self, start: float, words: str | None, lasting: float = 0.5) -> None:
        """The recognizer settles on the words a little after they end. No words is a noise."""
        self.at(start, lambda: self.floor.caller_began(VAD))
        self.at(start + lasting, lambda: self.floor.caller_stopped(VAD))
        if words is not None:
            self.at(start + lasting + 0.1, lambda: self.floor.words_heard(words, 0.9))


def ask(
    before: Callable[[Call], object],
    *,
    patience: float | None = 8,
    keypad: Slot | None = None,
    call: Call | None = None,
) -> tuple[Heard, Call]:
    async def work() -> tuple[Heard, Call]:
        the_call = call or Call()
        before(the_call)
        return await the_call.floor.ask(QUESTION, patience, keypad), the_call

    return run(work())


def said(text: str, *, over: bool = False, confidence: float = 0.9) -> tuple[CallerEvent, ...]:
    words = Hypothesis(text=SecretStr(text), confidence=confidence)
    return (SpeechEvent(barge_in=over, nbest=(words,)),)


SILENCE = (NoInputEvent(),)


# Answers


def test_answer_after_the_question_is_no_interruption() -> None:
    heard, _ = ask(lambda call: call.speaks(3, "yes please"))

    assert heard.events == said("yes please")


def test_no_answer_is_silence() -> None:
    assert ask(lambda _: None)[0].events == SILENCE


def test_caller_who_begins_in_time_may_finish_late() -> None:
    heard, _ = ask(lambda call: call.speaks(9.9, "yes", lasting=20))

    assert heard.events == said("yes")


def test_question_that_waits_for_no_answer_gives_silence_when_it_ends() -> None:
    async def work() -> tuple[Heard, float]:
        call = Call()
        heard = await call.floor.ask(QUESTION, None, None)
        return heard, asyncio.get_running_loop().time()

    heard, ended = run(work())

    assert (heard.events, ended) == (SILENCE, pytest.approx(0.1 + SECONDS))


def test_answer_said_in_two_breaths_is_one_answer() -> None:
    def pausing(call: Call) -> None:
        call.speaks(3, "yes")
        call.speaks(3.7, "please do")

    assert ask(pausing)[0].events == said("yes please do")


@pytest.mark.parametrize(
    ("keypad", "expected"), [(None, "four one"), (Slot.TICKET_REF, "four one seven two")]
)
def test_number_may_be_said_with_longer_pauses(keypad: Slot | None, expected: str) -> None:
    def in_groups(call: Call) -> None:
        call.speaks(3, "four one")
        call.speaks(4.4, "seven two")

    assert ask(in_groups, keypad=keypad)[0].events == said(expected)


def test_answer_times_are_when_we_began_and_when_they_finished() -> None:
    heard, _ = ask(lambda call: call.speaks(3, "yes"))

    assert (heard.began, heard.stopped) == (pytest.approx(0.1), pytest.approx(3.5))


def test_answer_is_as_sure_as_its_least_sure_words() -> None:
    def unsure(call: Call) -> None:
        call.speaks(3, "yes")
        call.at(3.65, lambda: call.floor.words_heard("maybe", 0.4))

    assert ask(unsure)[0].events == said("yes maybe", confidence=0.4)


@pytest.mark.parametrize("settled", [None, "yes"])
def test_words_the_recognizer_never_settles_on_cannot_be_a_yes(settled: str | None) -> None:
    """They count as an interruption, which nothing takes for a yes. The rest may still be used."""

    def unfinished(call: Call) -> None:
        call.speaks(3, settled)
        call.at(3.65, lambda: call.floor.words_coming("go ahead"))

    words = "yes go ahead" if settled else "go ahead"
    assert ask(unfinished)[0].events == said(words, over=True, confidence=UNSETTLED)


def test_clean_yes_after_words_that_were_cut_off_is_not_a_yes() -> None:
    """The lost part may have said the opposite."""

    def cut_off(call: Call) -> None:
        call.speaks(3, None)
        call.at(3.6, lambda: call.floor.words_heard("i dont", 0.9, settled=False))
        call.at(3.7, lambda: call.floor.words_heard("yes", 0.9))

    heard, _ = ask(cut_off)

    assert heard.events == said("i dont yes", over=True, confidence=UNSETTLED)


def test_words_only_the_recognizer_noticed_are_an_answer() -> None:
    def quietly(call: Call) -> None:
        call.at(4, lambda: call.floor.words_heard("yes", 0.9))

    assert ask(quietly)[0].events == said("yes")


def test_noise_that_never_stops_does_not_hold_the_call_for_ever() -> None:
    heard, _ = ask(lambda call: call.at(3, lambda: call.floor.caller_began(VAD)))

    assert heard.events == SILENCE


# Overlaps


@pytest.mark.parametrize("start", [0.05, 1.0, 2.05, 2.15])
def test_any_overlap_is_an_interruption(start: float) -> None:
    """Even before our first sound, and while the last of it is still on its way to them."""
    assert ask(lambda call: call.speaks(start, "yes"))[0].events == said("yes", over=True)


def test_overlap_stops_our_words() -> None:
    assert ask(lambda call: call.speaks(1, "wait"))[1].stops == 1


def test_overlap_only_the_recognizer_noticed_is_an_interruption() -> None:
    """Its first sign comes late, so words just after ours may have begun over them."""

    def quietly(call: Call) -> None:
        call.at(2.4, lambda: call.floor.words_heard("yes", 0.9))

    assert ask(quietly)[0].events == said("yes", over=True)


def test_noise_over_our_words_has_them_said_again_whole() -> None:
    def cough(call: Call) -> None:
        call.speaks(1, None)
        call.speaks(8, "yes")

    heard, call = ask(cough)

    assert (heard.events, call.said) == (said("yes"), [QUESTION, QUESTION])


def test_second_noise_does_not_stop_our_words() -> None:
    def coughs(call: Call) -> None:
        call.speaks(1, None)
        call.speaks(4, None)
        call.speaks(8, "yes")

    heard, call = ask(coughs)

    assert (heard.events, len(call.said)) == (said("yes"), 2)


def test_words_after_a_noise_still_interrupt() -> None:
    def cough_then_words(call: Call) -> None:
        call.speaks(1, None)
        call.speaks(4, "stop")

    assert ask(cough_then_words)[0].events == said("stop", over=True)


# Between the turns


def after_an_answer(then: Callable[[Call], Awaitable[object]]) -> object:
    async def work() -> object:
        call = Call()
        call.speaks(3, "yes")
        await call.floor.ask(QUESTION, 8, None)
        return await then(call)

    return run(work())


def test_caller_who_was_answered_has_not_spoken() -> None:
    async def then(call: Call) -> bool:
        return call.floor.has_spoken()

    assert after_an_answer(then) is False


@pytest.mark.parametrize(
    ("words", "wait", "expected"),
    [("wait no", 0.2, True), ("wait no", 30, True), (None, 0.2, True), (None, 30, False)],
)
def test_late_words_count_at_once_and_a_noise_only_for_a_moment(
    words: str | None, wait: float, expected: bool
) -> None:
    async def then(call: Call) -> bool:
        call.speaks(0.1, words)
        await asyncio.sleep(wait)
        return call.floor.has_spoken()

    assert after_an_answer(then) is expected


def test_late_words_come_back_in_place_of_the_next_question() -> None:
    async def then(call: Call) -> tuple[object, int]:
        call.speaks(0.1, "wait no")
        await asyncio.sleep(3)
        return (await call.floor.ask("Next?", 8, None)).events, len(call.said)

    assert after_an_answer(then) == (said("wait no", over=True), 1)


def test_words_kept_back_by_late_speech_are_reported_unsaid() -> None:
    async def then(call: Call) -> bool:
        call.speaks(0.1, "thanks")
        await asyncio.sleep(3)
        return (await call.floor.ask("Next?", None, None)).unsaid

    assert after_an_answer(then) is True


@pytest.mark.parametrize(("start", "unsaid"), [(0.05, True), (1.0, False)])
def test_words_stopped_before_their_first_sound_are_reported_unsaid(
    start: float, unsaid: bool
) -> None:
    assert ask(lambda call: call.speaks(start, "thanks"))[0].unsaid is unsaid


def test_late_noise_does_not_stop_the_next_question() -> None:
    async def then(call: Call) -> str:
        call.speaks(0.1, None)
        await asyncio.sleep(0.2)
        await call.floor.ask("Next?", 8, None)
        return call.said[-1]

    assert after_an_answer(then) == "Next?"


def test_holding_phrase_gives_the_time_of_its_first_sound() -> None:
    async def then(call: Call) -> bool:
        now = asyncio.get_running_loop().time()
        return await call.floor.fill("One moment.") == pytest.approx(now + 0.1)

    assert after_an_answer(then)


def test_words_over_a_holding_phrase_stop_it_and_are_kept() -> None:
    async def then(call: Call) -> tuple[object, int]:
        call.speaks(1, "wait no")
        await call.floor.fill("One moment.")
        stopped = call.stops
        return (await call.floor.ask("Next?", 8, None)).events, stopped

    assert after_an_answer(then) == (said("wait no", over=True), 1)


def test_holding_phrase_is_not_said_to_a_caller_who_is_talking() -> None:
    async def then(call: Call) -> tuple[float | None, int]:
        call.floor.caller_began(VAD)
        return await call.floor.fill("One moment."), len(call.said)

    assert after_an_answer(then) == (None, 1)


# Digits and hanging up


def test_digits_for_a_number_we_asked_for_are_the_answer() -> None:
    heard, call = ask(
        lambda call: call.at(1, lambda: call.floor.digits_typed("40799")),
        keypad=Slot.EMPLOYEE_ID,
    )

    keyed = KeypadEvent(slot=Slot.EMPLOYEE_ID, digits=SecretStr("40799"))
    assert (heard.events, call.stops) == ((keyed,), 1)


def test_digits_nobody_asked_for_are_nothing() -> None:
    heard, _ = ask(lambda call: call.at(3, lambda: call.floor.digits_typed("40799")))

    assert heard.events == SILENCE


@pytest.mark.parametrize("when", [1, 3])
def test_caller_who_leaves_ends_the_question(when: float) -> None:
    heard, _ = ask(lambda call: call.at(when, call.floor.caller_left))

    assert heard.events == (HangupEvent(),)


def test_last_words_of_a_caller_who_leaves_are_kept() -> None:
    def bye(call: Call) -> None:
        call.speaks(3, "never mind")
        call.at(3.65, call.floor.caller_left)

    assert ask(bye)[0].events == (*said("never mind"), HangupEvent())


def test_nothing_is_said_to_a_caller_who_has_left() -> None:
    def gone(call: Call) -> None:
        call.floor.caller_left()

    heard, call = ask(gone)

    assert (heard.events, call.said) == ((HangupEvent(),), [])


# Vendors that fail


@pytest.mark.parametrize("when", [0.05, 1, 3])
def test_question_during_which_a_vendor_is_replaced_is_no_answer(when: float) -> None:
    with pytest.raises(SpeechSwitched):
        ask(lambda call: call.at(when, call.floor.broke))


def test_yes_given_before_a_vendor_is_replaced_is_dropped() -> None:
    async def work() -> tuple[bool, object]:
        call = Call()
        call.speaks(3, "yes")
        call.at(3.7, call.floor.broke)
        with pytest.raises(SpeechSwitched):
            await call.floor.ask(QUESTION, 8, None)
        return call.floor.has_spoken(), (await call.floor.ask(QUESTION, 8, None)).events

    assert run(work()) == (False, SILENCE)


def test_words_that_end_early_were_cut_off_by_a_vendor() -> None:
    with pytest.raises(SpeechSwitched):
        ask(lambda call: call.at(1, lambda: call.floor.words_ended(whole=False)))


def test_vendor_that_makes_no_sound_is_replaced() -> None:
    call = Call()
    call.mute = call.replaced = True

    with pytest.raises(SpeechSwitched):
        ask(lambda _: None, call=call)
    assert call.failures == 1


def test_last_vendor_that_makes_no_sound_loses_the_line() -> None:
    call = Call()
    call.mute = True

    with pytest.raises(SpeechLost):
        ask(lambda _: None, call=call)


def test_vendor_that_nobody_replaces_loses_the_line() -> None:
    call = Call()
    call.mute = True

    async def nobody() -> None:
        call.failures += 1

    call.failed = nobody  # type: ignore[method-assign]

    with pytest.raises(SpeechLost):
        ask(lambda _: None, call=call)


@pytest.mark.parametrize("ended", [Floor.lost, Floor.caller_left])
def test_line_that_ended_withdraws_what_was_agreed(ended: Callable[[Floor], None]) -> None:
    """Between a yes and its write there is no question that would find out."""

    async def work() -> bool:
        call = Call()
        ended(call.floor)
        return call.floor.has_spoken()

    assert run(work())


def test_question_is_stopped_when_speech_is_lost_under_it() -> None:
    call = Call()
    with pytest.raises(SpeechLost):
        ask(lambda _: call.at(1, call.floor.lost), call=call)

    assert call.stops == 1


def test_nothing_is_asked_once_speech_is_lost() -> None:
    call = Call()
    call.floor.lost()

    with pytest.raises(SpeechLost):
        ask(lambda _: None, call=call)
    assert call.said == []


# The end


def test_last_words_are_said_whatever_the_caller_does() -> None:
    async def then(call: Call) -> tuple[int, float]:
        call.speaks(0.5, "one more thing")
        start = asyncio.get_running_loop().time()
        await call.floor.tell("Goodbye.")
        return call.stops, round(asyncio.get_running_loop().time() - start, 3)

    assert after_an_answer(then) == (0, 0.1 + SECONDS)


def test_last_words_cut_off_by_a_vendor_are_said_again() -> None:
    async def then(call: Call) -> list[str]:
        call.at(1, call.floor.broke)
        await call.floor.tell("Goodbye.")
        return call.said[1:]

    assert after_an_answer(then) == ["Goodbye.", "Goodbye."]


def test_last_words_never_raise() -> None:
    async def then(call: Call) -> list[str]:
        call.floor.lost()
        await call.floor.tell("Goodbye.")
        return call.said[1:]

    assert after_an_answer(then) == []


def test_saved_clip_plays_though_speech_is_lost() -> None:
    async def then(call: Call) -> float:
        call.floor.lost()
        start = asyncio.get_running_loop().time()
        await call.floor.play(lambda: call.say("the clip"))
        return round(asyncio.get_running_loop().time() - start, 3)

    assert after_an_answer(then) == 0.1 + SECONDS
