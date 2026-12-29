"""A real Pipecat pipeline over speech services that break. No network and no vendor (VOI-12)."""

import asyncio

import pytest
from pydantic import SecretStr
from support.speech import CLIP, SpeechTest

from deskagent.adapters.voice.words import UNKNOWN_CONFIDENCE
from deskagent.contracts import CallerEvent, Hypothesis, NoInputEvent, Slot, SpeechEvent
from deskagent.ports import SpeechLost, SpeechSwitched


def sure(text: str) -> SpeechEvent:
    words = Hypothesis(text=SecretStr(text), confidence=UNKNOWN_CONFIDENCE)
    return SpeechEvent(barge_in=False, nbest=(words,))


QUESTION = "Shall I do that?"
AFTER = 0.5  # our words are over by then


def said(event: CallerEvent) -> tuple[str, bool]:
    assert isinstance(event, SpeechEvent)
    return event.nbest[0].text.get_secret_value(), event.barge_in


async def test_question_and_answer_go_through_the_pipeline() -> None:
    async with SpeechTest("Yes, please.").running() as call:
        call.speaks(AFTER)
        heard = await call.line.ask(QUESTION, patience=2)

    assert (heard.events, call.voices[0].said) == (
        (sure("yes please"),),
        [QUESTION],
    )


async def test_speaking_over_the_desk_stops_it_and_is_an_interruption() -> None:
    async with SpeechTest("Wait, no.").running() as call:
        call.speaks(0.05)
        heard = await call.line.ask(QUESTION, patience=2)
        played = call.loudspeaker.played

    assert (said(heard.events[0]), played < 5) == (("wait no", True), True)


async def test_silence_is_given_back_when_the_time_is_up() -> None:
    async with SpeechTest().running() as call:
        heard = await call.line.ask(QUESTION, patience=0.3)

    assert heard.events == (NoInputEvent(),)


async def test_late_speech_is_known_at_once_and_comes_back_next() -> None:
    async with SpeechTest("yes", "wait no").running() as call:
        call.speaks(AFTER)
        await call.line.ask(QUESTION, patience=2)
        call.speaks()
        await asyncio.sleep(0.2)
        known = call.line.has_spoken()
        heard = await call.line.ask("Next?", patience=2)

    assert (known, said(heard.events[0]), call.voices[0].said) == (
        True,
        ("wait no", True),
        [QUESTION],
    )


async def test_caller_only_the_vendor_hears_is_heard() -> None:
    async with SpeechTest().running() as call:
        asyncio.get_running_loop().call_later(
            AFTER, lambda: asyncio.ensure_future(call.ears[0].hears("Yes,", "Yes, please."))
        )
        heard = await call.line.ask(QUESTION, patience=2)

    assert said(heard.events[0]) == ("yes please", False)


async def test_yes_the_vendor_never_settles_on_is_not_a_clean_answer() -> None:
    async with SpeechTest().running() as call:
        asyncio.get_running_loop().call_later(
            AFTER, lambda: asyncio.ensure_future(call.ears[0].guesses("Yes, please"))
        )
        heard = await call.line.ask(QUESTION, patience=2)

    assert said(heard.events[0]) == ("yes please", True)


async def test_yes_the_vendor_was_cut_off_in_is_not_a_clean_answer() -> None:
    """Whether or not we hear of the lost connection first."""
    async with SpeechTest().running() as call:
        asyncio.get_running_loop().call_later(
            AFTER, lambda: asyncio.ensure_future(call.ears[0].is_cut_short("Yes, please"))
        )
        heard = await call.line.ask(QUESTION, patience=2)

    assert said(heard.events[0]) == ("yes please", True)


async def test_both_recognizers_are_told_the_names_newest_first() -> None:
    async with SpeechTest().running() as call:
        await call.line.expect(["Marlow Quay", "Cobalt Court"])
        await call.line.expect(["Cobalt Court", "Desk 4-117"])
        await asyncio.sleep(0.05)
        told = [ear.names for ear in call.ears]

    assert told == [["Desk 4-117", "Marlow Quay", "Cobalt Court"]] * 2


# One provider down


async def test_voice_that_breaks_mid_sentence_is_replaced() -> None:
    async with SpeechTest("yes", voice="error").running() as call:
        with pytest.raises(SpeechSwitched):
            await call.line.ask(QUESTION, patience=2)
        call.speaks(AFTER)
        heard = await call.line.ask(QUESTION, patience=2)

    assert (said(heard.events[0]), call.voices[1].said, call.line.switches) == (
        ("yes", False),
        [QUESTION],
        1,
    )


async def test_replaced_voice_that_says_it_has_finished_does_not_cut_the_next_one_short() -> None:
    """Or half a question about a write would pass for all of it."""
    async with SpeechTest(voice="late end").running() as call:
        with pytest.raises(SpeechSwitched):
            await call.line.ask(QUESTION, patience=2)
        before = call.loudspeaker.played
        await call.line.ask(QUESTION, patience=0.1)

    assert call.loudspeaker.played - before == 5  # all of it


async def test_voice_that_makes_no_sound_is_replaced() -> None:
    async with SpeechTest(voice="silent").running() as call:
        with pytest.raises(SpeechSwitched):
            await call.line.ask(QUESTION, patience=2)
        await call.line.ask(QUESTION, patience=0.1)

    assert call.voices[1].said == [QUESTION]


async def test_voice_that_comes_back_by_itself_is_kept_but_the_question_is_not() -> None:
    async with SpeechTest(voice="drop").running() as call:
        with pytest.raises(SpeechSwitched):
            await call.line.ask(QUESTION, patience=2)
        await call.line.ask(QUESTION, patience=0.1)

    assert ([len(voice.said) for voice in call.voices], call.line.switches) == ([2, 0], 1)


async def test_recognizer_that_breaks_during_a_question_is_replaced() -> None:
    async with SpeechTest("lost", backup=("yes",)).running() as call:
        asyncio.get_running_loop().call_later(
            0.1, lambda: asyncio.ensure_future(call.ears[0].fail())
        )
        with pytest.raises(SpeechSwitched):
            await call.line.ask(QUESTION, patience=2)
        call.speaks(AFTER)
        heard = await call.line.ask(QUESTION, patience=2)

    assert said(heard.events[0]) == ("yes", False)


async def test_replaced_recognizer_that_still_says_yes_is_not_heard() -> None:
    """It is the answer to the question that was cut off, not to the one asked again."""
    async with SpeechTest().running() as call:
        await call.ears[0].fail()
        await asyncio.sleep(0.05)
        asyncio.get_running_loop().call_later(
            AFTER, lambda: asyncio.ensure_future(call.ears[0].says_late("Yes, please."))
        )
        heard = await call.line.ask(QUESTION, patience=1)

    assert heard.events == (NoInputEvent(),)


async def test_replaced_recognizer_that_still_guesses_does_not_interrupt() -> None:
    async with SpeechTest("yes", backup=("no",)).running() as call:
        await call.ears[0].fail()
        await asyncio.sleep(0.05)
        asyncio.get_running_loop().call_later(
            0.1, lambda: asyncio.ensure_future(call.ears[0].guesses("yes"))
        )
        call.speaks(AFTER)
        heard = await call.line.ask(QUESTION, patience=2)

    assert said(heard.events[0]) == ("no", False)


async def test_backup_recognizer_hears_nothing_until_it_is_needed() -> None:
    """The caller's voice goes to one vendor at a time."""
    async with SpeechTest("yes").running() as call:
        call.speaks(AFTER)
        await call.line.ask(QUESTION, patience=2)

    assert (call.ears[0].sounds > 0, call.ears[1].sounds) == (True, 0)


@pytest.mark.parametrize("how", ["fail", "drop"])
async def test_trouble_between_two_questions_is_counted(how: str) -> None:
    """So a yes given before it no longer allows a write."""
    async with SpeechTest("yes").running() as call:
        call.speaks(AFTER)
        await call.line.ask(QUESTION, patience=2)
        await getattr(call.ears[0], how)()
        await asyncio.sleep(0.05)

        assert call.line.switches == 1


# Both providers down


async def test_line_is_lost_when_both_voices_break() -> None:
    async with SpeechTest(voice="error", backup_voice="error").running() as call:
        with pytest.raises(SpeechSwitched):
            await call.line.ask(QUESTION, patience=2)
        with pytest.raises(SpeechLost):
            await call.line.ask(QUESTION, patience=2)


async def test_line_is_lost_when_both_recognizers_break() -> None:
    async with SpeechTest().running() as call:
        for ear in call.ears:
            await ear.fail()
            await asyncio.sleep(0.05)

        with pytest.raises(SpeechLost):
            await call.line.ask(QUESTION, patience=2)


@pytest.mark.parametrize("how", ["recognizers", "pipeline"])
async def test_speech_lost_after_a_yes_is_known_before_the_next_question(how: str) -> None:
    """The gateway asks this just before a write or a push leaves."""
    async with SpeechTest("yes").running() as call:
        call.speaks(AFTER)
        await call.line.ask(QUESTION, patience=2)
        if how == "pipeline":
            await call.line._worker.cancel()
        else:
            for ear in call.ears:
                await ear.fail()
        await asyncio.sleep(0.05)

        assert call.line.has_spoken()


async def test_pipeline_that_stops_by_itself_is_lost_speech() -> None:
    async with SpeechTest().running() as call:
        await call.line._worker.cancel()

        with pytest.raises(SpeechLost):
            await call.line.ask(QUESTION, patience=2)


async def test_pipeline_that_does_not_start_is_lost_speech(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("deskagent.adapters.voice.line.STARTING_SECONDS", 0)
    with pytest.raises(SpeechLost):
        async with SpeechTest().running():
            pass


async def test_question_is_not_heard_under_the_saved_clip() -> None:
    async with SpeechTest().running() as call:

        def both_break() -> None:
            call.breaking = [asyncio.ensure_future(ear.fail()) for ear in call.ears]

        asyncio.get_running_loop().call_later(0.05, both_break)
        with pytest.raises(SpeechLost):
            await call.line.ask(QUESTION, patience=2)
        before = call.loudspeaker.played
        await call.line.apologise()
        await asyncio.sleep(0.1)

    assert call.loudspeaker.played - before == 5  # only the clip


async def test_saved_clip_plays_and_its_words_are_shown_once_speech_is_lost() -> None:
    async with SpeechTest().running() as call:
        for ear in call.ears:
            await ear.fail()
            await asyncio.sleep(0.05)
        await call.line.apologise()
        played = call.loudspeaker.played

    assert (played >= 5, call.shown) == (True, [{"type": "notice", "text": CLIP.words}])


# The page, and the end


async def test_page_takes_digits_only_while_a_number_is_asked_for() -> None:
    async with SpeechTest().running() as call:
        await call.line.ask("Which number?", patience=0.1, keypad=Slot.EMPLOYEE_ID)

    assert call.shown == [{"type": "keypad", "on": True}, {"type": "keypad", "on": False}]


async def test_line_is_closed_once_after_the_last_words() -> None:
    async with SpeechTest().running() as call:
        await call.line.close("Goodbye.")
        await call.line.close(None)

    assert (call.voices[0].said, call.shown) == (["Goodbye."], [{"type": "ended"}])


async def test_nothing_the_caller_or_the_desk_said_is_logged(
    capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    async with SpeechTest("purple keyboard", voice="error").running() as call:
        with pytest.raises(SpeechSwitched):
            await call.line.ask("secret question", patience=2)
        call.speaks(AFTER)
        await call.line.ask("secret question", patience=2)
    shown = capfd.readouterr()
    logged = shown.out + shown.err + caplog.text

    assert not any(words in logged for words in ("purple", "keyboard", "secret question"))
