"""Real answers are recorded once and replayed without a model."""

import json
from pathlib import Path

import pytest
from support.models import CTX, NO, PROMPT, YES, Bench, Question, Verdict

from deskagent.adapters.llm.prompt_book import Prompt, PromptBook
from deskagent.adapters.llm.recordings import (
    NoRecording,
    RecordedLLM,
    Recorder,
    load_recordings,
)
from deskagent.adapters.llm.requests import RequestBook
from deskagent.contracts import ModelRole, RedactedText
from deskagent.ports import ModelInputBlocked, ModelUnavailable
from deskagent.settings import ConfigError


def replay(
    folder: Path, *, prompt: Prompt = PROMPT, strict: bool = False
) -> tuple[Bench, RecordedLLM]:
    bench = Bench()
    requests = RequestBook(PromptBook({"review": prompt}))
    held = load_recordings(folder)
    return bench, RecordedLLM(requests, held, bench.report, strict=strict)


async def ask(llm: RecordedLLM, about: str = "a write") -> Verdict:
    question = Question(about=RedactedText(about))
    return await llm.complete(CTX, ModelRole.CRITIC, "review", question, Verdict)


async def test_recording_is_replayed_for_the_same_request(tmp_path: Path) -> None:
    await Bench(first=(NO,), recorder=Recorder(tmp_path)).ask()

    assert await ask(replay(tmp_path)[1]) == Verdict(approved=False)


async def test_recording_replay_names_the_model_that_answered(tmp_path: Path) -> None:
    await Bench(recorder=Recorder(tmp_path)).ask()
    bench, llm = replay(tmp_path)
    await ask(llm)

    assert (await bench.traces())[0].model == "first"


async def test_recording_missing_counts_as_no_model(tmp_path: Path) -> None:
    bench, llm = replay(tmp_path)
    with pytest.raises(ModelUnavailable):
        await ask(llm)

    assert bench.report.use.as_dict()["not_recorded"] == 1


async def test_recording_missing_fails_a_strict_test(tmp_path: Path) -> None:
    with pytest.raises(NoRecording):
        await ask(replay(tmp_path, strict=True)[1])


async def test_recording_is_not_used_after_the_prompt_changes(tmp_path: Path) -> None:
    await Bench(recorder=Recorder(tmp_path)).ask()
    newer = Prompt(name="review", version="4", sha256="e" * 64, text="Review it well.")

    with pytest.raises(NoRecording):
        await ask(replay(tmp_path, prompt=newer, strict=True)[1])


async def test_recording_holds_no_secret_from_the_request(tmp_path: Path) -> None:
    await Bench(recorder=Recorder(tmp_path)).ask("The password is Falcon88, drops")

    assert "Falcon88" not in (tmp_path / "review.jsonl").read_text("utf-8")


async def test_recording_of_a_screened_request_is_found_again(tmp_path: Path) -> None:
    await Bench(first=(NO,), recorder=Recorder(tmp_path)).ask("The password is Falcon88, drops")

    reply = await ask(replay(tmp_path)[1], "The password is Falcon88, drops")

    assert reply == Verdict(approved=False)


@pytest.mark.parametrize("word", ["Falcon88", "falcon"])
def test_recording_an_answer_that_holds_a_secret_is_not_kept(tmp_path: Path, word: str) -> None:
    requests = RequestBook(PromptBook({"review": PROMPT}))
    question = Question(about=RedactedText("a write"))
    prepared = requests.prepare(ModelRole.CRITIC, "review", question, Question)

    Recorder(tmp_path).keep(prepared, "first", Question(about=RedactedText(f"password is {word}")))

    assert list(tmp_path.iterdir()) == []


async def test_recording_the_latest_answer_wins(tmp_path: Path) -> None:
    await Bench(first=(YES,), recorder=Recorder(tmp_path)).ask()
    await Bench(first=(NO,), recorder=Recorder(tmp_path)).ask()

    assert await ask(replay(tmp_path)[1]) == Verdict(approved=False)


async def test_recordings_of_one_model_leave_out_a_later_answer_of_another(tmp_path: Path) -> None:
    await Bench(first=(NO,), recorder=Recorder(tmp_path)).ask()
    file = tmp_path / "review.jsonl"
    other = {**json.loads(file.read_text("utf-8")), "model": "second", "reply": {"approved": True}}
    with file.open("a", encoding="utf-8") as lines:
        lines.write(json.dumps(other) + "\n")

    held = load_recordings(tmp_path, model="first")

    assert [each.reply for each in held.values()] == [{"approved": False}]


async def test_recording_that_no_longer_fits_the_reply_counts_as_missing(tmp_path: Path) -> None:
    await Bench(recorder=Recorder(tmp_path)).ask()
    file = tmp_path / "review.jsonl"
    held = json.loads(file.read_text("utf-8"))
    file.write_text(json.dumps({**held, "reply": {"approved": "perhaps"}}) + "\n", "utf-8")

    with pytest.raises(NoRecording):
        await ask(replay(tmp_path, strict=True)[1])


def test_recordings_folder_that_does_not_exist_holds_none(tmp_path: Path) -> None:
    assert load_recordings(tmp_path / "none") == {}


def test_recordings_broken_line_is_named_and_not_shown(tmp_path: Path) -> None:
    (tmp_path / "review.jsonl").write_text('{"reply": "private words"}\n', encoding="utf-8")

    with pytest.raises(ConfigError) as caught:
        load_recordings(tmp_path)

    assert ("review.jsonl line 1" in str(caught.value), "private" in str(caught.value)) == (
        True,
        False,
    )


async def test_recording_that_cannot_be_written_does_not_lose_the_answer(tmp_path: Path) -> None:
    bench = Bench(recorder=Recorder(tmp_path / "missing"))

    assert await bench.ask() == Verdict(approved=True)


def test_recordings_that_are_not_text_are_named(tmp_path: Path) -> None:
    (tmp_path / "review.jsonl").write_bytes(b"\xff\xfe")

    with pytest.raises(ConfigError, match=r"review\.jsonl"):
        load_recordings(tmp_path)


async def test_recorded_answers_still_need_a_screened_question(tmp_path: Path) -> None:
    bench, llm = replay(tmp_path)
    with pytest.raises(ModelInputBlocked):
        await ask(llm, "the password is falcon")

    assert bench.report.use.as_dict()["not_recorded"] == 0
