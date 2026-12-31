"""What a model was sent and what it answered, shown apart from the traces.

Phoenix is given this text. A trace and a run folder never hold it (docs/adr/phoenix-traces.md).
"""

import json
from pathlib import Path

import pytest
from support.models import CTX, PROMPT, YES, Bench, Question, Verdict

from deskagent.adapters.llm.prompt_book import PromptBook
from deskagent.adapters.llm.provider import Refused
from deskagent.adapters.llm.recordings import RecordedLLM, Recorder, load_recordings
from deskagent.adapters.llm.requests import NOT_SHOWN, RequestBook
from deskagent.contracts import ModelRole, RedactedText, TraceEvent
from deskagent.ports import ModelText, ModelUnavailable, PortError


class Shown:
    """Keeps the text it was shown, and the event each was for."""

    def __init__(self) -> None:
        self.texts: list[tuple[TraceEvent, ModelText]] = []

    def model_text(self, event: TraceEvent, text: ModelText) -> None:
        self.texts.append((event, text))

    @property
    def only(self) -> ModelText:
        ((_, text),) = self.texts
        return text


async def test_request_a_model_answered_is_shown_with_its_prompt_its_data_and_the_answer() -> None:
    shown = Shown()

    await Bench(texts=shown).ask("a write")

    assert shown.only == ModelText(
        system="Review the write.", user='{"about": "a write"}', answer='{"approved": true}'
    )


async def test_request_is_shown_as_the_model_was_sent_it() -> None:
    shown = Shown()
    bench = Bench(texts=shown)

    await bench.ask("The password is Falcon88, drops")

    sent, _ = bench.providers[0].asked[0]
    assert (shown.only.system, shown.only.user) == (sent.system, sent.user)


async def test_request_is_shown_without_the_secret_that_was_cut_out_of_it() -> None:
    shown = Shown()

    await Bench(texts=shown).ask("The password is Falcon88, drops")

    assert "Falcon88" not in shown.only.model_dump_json()


async def test_request_is_shown_for_the_event_that_is_recorded() -> None:
    shown = Shown()
    bench = Bench(texts=shown)

    await bench.ask()

    ((event, _),) = shown.texts
    assert await bench.stores.ports().trace_reads.all_events() == (event,)


async def test_request_is_shown_before_its_event_is_recorded() -> None:
    """The trace file tells Phoenix of an event as soon as it holds it."""
    bench = Bench()
    order: list[str] = []

    class Texts:
        def model_text(self, event: TraceEvent, text: ModelText) -> None:
            order.append("shown")

    class Traces:
        async def record(self, event: TraceEvent) -> None:
            order.append("recorded")

    bench.report._texts, bench.report._traces = Texts(), Traces()  # type: ignore[assignment]

    await bench.ask()

    assert order == ["shown", "recorded"]


async def test_trace_of_a_request_holds_none_of_its_text() -> None:
    bench = Bench(texts=Shown())

    await bench.ask("a write to the huddle rooms")

    (event,) = await bench.stores.ports().trace_reads.all_events()
    assert not {"huddle", "Review", "approved"} & set(
        event.model_dump_json().replace('"', " ").split()
    )


async def test_request_no_model_answered_is_shown_without_an_answer() -> None:
    shown = Shown()

    with pytest.raises(PortError):
        await Bench(first=(Refused(),), second=(Refused(),), texts=shown).ask()

    assert shown.only.answer is None


async def test_request_without_anywhere_to_show_it_is_reported_as_before() -> None:
    bench = Bench()

    await bench.ask()

    assert len(await bench.stores.ports().trace_reads.all_events()) == 1


def test_answer_that_may_hold_a_secret_is_not_shown() -> None:
    requests = RequestBook(PromptBook({"review": PROMPT}))
    question = Question(about=RedactedText("a write"))
    prepared = requests.prepare(ModelRole.CRITIC, "review", question, Question)

    text = prepared.text(Question(about=RedactedText("password is Falcon88")))

    assert text.answer == NOT_SHOWN


async def test_replayed_request_is_shown_with_the_recorded_answer(tmp_path: Path) -> None:
    await Bench(recorder=Recorder(tmp_path)).ask()
    shown = Shown()
    bench = Bench(texts=shown)
    requests = RequestBook(PromptBook({"review": PROMPT}))
    replay = RecordedLLM(requests, load_recordings(tmp_path), bench.report)

    await replay.complete(
        CTX, ModelRole.CRITIC, "review", Question(about=RedactedText("a write")), Verdict
    )

    assert json.loads(shown.only.answer or "") == json.loads(YES)


async def test_replayed_request_with_no_recording_is_shown_without_an_answer(
    tmp_path: Path,
) -> None:
    shown = Shown()
    bench = Bench(texts=shown)
    requests = RequestBook(PromptBook({"review": PROMPT}))
    replay = RecordedLLM(requests, load_recordings(tmp_path), bench.report)

    with pytest.raises(ModelUnavailable):
        await replay.complete(
            CTX, ModelRole.CRITIC, "review", Question(about=RedactedText("a write")), Verdict
        )

    assert shown.only == ModelText(system="Review the write.", user='{"about": "a write"}')
