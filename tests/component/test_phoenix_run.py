"""`deskagent run` and `deskagent phoenix` with a pretend Phoenix, as a person would start them."""

import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from support.broken_service import hang_up
from support.phoenix import Kept, PhoenixServer, phoenix_server
from support.service import mock_service
from support.small_queue import write_small_queue

from deskagent import cli
from deskagent.adapters.files import held_history
from deskagent.cli import main
from deskagent.observability.phoenix_spans import OUTSIDE_CALLS, project_name

SCENARIOS = ("V03", "S02", "A03")
Start = Callable[..., int]


@pytest.fixture
def url(tmp_path: Path) -> Iterator[str]:
    data, _ = write_small_queue(tmp_path, *SCENARIOS)
    with mock_service(data, tmp_path / "state.sqlite") as address:
        yield address


@pytest.fixture
def phoenix(monkeypatch: pytest.MonkeyPatch) -> Iterator[PhoenixServer]:
    """Running, and named in the settings. Whether a run sends to it is up to each test."""
    with phoenix_server() as server:
        monkeypatch.setenv("DESK_PHOENIX__URL", server.url)
        monkeypatch.setenv("DESK_PHOENIX__TIMEOUT_SECONDS", "0.5")
        yield server


@pytest.fixture
def other() -> Iterator[PhoenixServer]:
    with phoenix_server() as server:
        yield server


@pytest.fixture
def switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DESK_PHOENIX__ENABLED", "true")


@pytest.fixture
def run(
    url: str, tmp_path: Path, restore_process_hooks: None, monkeypatch: pytest.MonkeyPatch
) -> Start:
    monkeypatch.setenv("DESK_MODELS__RECORDINGS_FOLDER", str(tmp_path / "no_recordings"))

    def start(*more: str) -> int:
        where = ["--service-url", url, "--run-dir", str(tmp_path / "run")]
        return main(["run", "--mode", "offline", *where, *more])

    return start


@pytest.fixture
def load(tmp_path: Path, restore_process_hooks: None) -> Start:
    def start(*more: str) -> int:
        return main(["phoenix", "--run-dir", str(tmp_path / "run"), *more])

    return start


def trace_lines(tmp_path: Path) -> int:
    return len((tmp_path / "run" / "traces.jsonl").read_text("utf-8").splitlines())


def calls(tmp_path: Path) -> list[str]:
    held = json.loads((tmp_path / "run" / "submissions.json").read_text("utf-8"))
    return [entry["call_id"] for entry in held]


def positions(server: PhoenixServer) -> list[int]:
    return sorted(
        kept.attributes["desk.position"]
        for kept in server.spans.values()
        if "desk.position" in kept.attributes
    )


TEXT = ("input.", "output.", "llm.input_messages.", "llm.output_messages.")


def without_text(server: PhoenixServer) -> dict[bytes, Kept]:
    """Every span as Phoenix holds it, less what its model was sent and answered."""
    return {
        span_id: replace(
            kept,
            attributes={
                name: held for name, held in kept.attributes.items() if not name.startswith(TEXT)
            },
        )
        for span_id, kept in server.spans.items()
    }


def model_spans(server: PhoenixServer) -> list[Kept]:
    return [
        kept
        for kept in server.spans.values()
        if kept.attributes["openinference.span.kind"] == "LLM"
    ]


def checker_report(tmp_path: Path) -> Path:
    per_call = [
        {"call_id": call, "passed": True, "checks": {"outcome": True}, "violations": []}
        for call in calls(tmp_path)
    ]
    path = tmp_path / "report.json"
    path.write_text(json.dumps({"per_call": per_call}), "utf-8")
    return path


def test_run_command_as_shipped_asks_phoenix_nothing(run: Start, phoenix: PhoenixServer) -> None:
    run()

    assert phoenix.requests == []


@pytest.mark.usefixtures("switched_on")
def test_run_command_with_phoenix_on_sends_every_event_of_the_trace_file(
    run: Start, phoenix: PhoenixServer, tmp_path: Path
) -> None:
    run()

    assert positions(phoenix) == list(range(trace_lines(tmp_path)))


@pytest.mark.usefixtures("switched_on")
def test_run_command_with_phoenix_on_sends_a_span_for_each_call_it_closed(
    run: Start, phoenix: PhoenixServer, tmp_path: Path
) -> None:
    run()

    assert [len(phoenix.named(call)) for call in calls(tmp_path)] == [1, 1, 1]


@pytest.mark.usefixtures("switched_on")
def test_run_command_with_phoenix_on_sends_the_span_above_what_was_outside_any_call(
    run: Start, phoenix: PhoenixServer
) -> None:
    run()

    assert len(phoenix.named(OUTSIDE_CALLS)) == 1


@pytest.mark.usefixtures("switched_on")
def test_run_command_with_phoenix_on_puts_the_run_in_a_project_of_its_own(
    run: Start, phoenix: PhoenixServer, tmp_path: Path
) -> None:
    run()

    assert phoenix.projects() == {project_name("offline", held_history(tmp_path / "run").run_id)}


@pytest.mark.usefixtures("switched_on")
def test_run_command_with_phoenix_on_says_where_the_traces_are(
    run: Start, phoenix: PhoenixServer, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run()

    project = project_name("offline", held_history(tmp_path / "run").run_id)
    assert f"phoenix: {len(phoenix.spans)} spans sent to project {project}\n" in (
        capsys.readouterr().out
    )


def test_run_command_as_shipped_says_nothing_of_phoenix(
    run: Start, capsys: pytest.CaptureFixture[str]
) -> None:
    run()

    assert "phoenix" not in capsys.readouterr().out


@pytest.mark.usefixtures("switched_on")
def test_run_command_works_every_call_while_phoenix_is_down(
    run: Start, phoenix: PhoenixServer, tmp_path: Path
) -> None:
    phoenix.instead = hang_up

    assert (run(), len(calls(tmp_path))) == (0, 3)


@pytest.mark.usefixtures("switched_on")
def test_run_command_says_how_to_load_what_phoenix_did_not_take(
    run: Start, phoenix: PhoenixServer, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    phoenix.instead = hang_up

    run()

    load = f"python -m deskagent.cli phoenix --run-dir {tmp_path / 'run'}"
    assert f"spans were not sent: load them with: {load}\n" in capsys.readouterr().out


@pytest.mark.usefixtures("switched_on")
def test_run_command_keeps_phoenix_out_of_the_run_folder(
    run: Start, phoenix: PhoenixServer, tmp_path: Path
) -> None:
    phoenix.instead = hang_up

    run()

    assert "phoenix" not in (tmp_path / "run" / "traces.jsonl").read_text("utf-8")


@pytest.mark.usefixtures("switched_on")
def test_run_command_recovered_with_phoenix_on_sends_no_event_twice(
    run: Start, phoenix: PhoenixServer, tmp_path: Path
) -> None:
    run()
    run("--recover")

    assert positions(phoenix) == list(range(trace_lines(tmp_path)))


def test_phoenix_command_loads_a_run_that_was_not_sent(
    run: Start, load: Start, phoenix: PhoenixServer, tmp_path: Path
) -> None:
    run()

    load()

    assert positions(phoenix) == list(range(trace_lines(tmp_path)))


@pytest.mark.usefixtures("switched_on")
def test_phoenix_command_gives_each_span_the_id_and_content_the_run_gave_it(
    run: Start,
    load: Start,
    phoenix: PhoenixServer,
    other: PhoenixServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run()
    monkeypatch.setenv("DESK_PHOENIX__URL", other.url)

    load()

    assert other.spans == without_text(phoenix)


@pytest.mark.usefixtures("switched_on")
def test_run_command_with_phoenix_on_shows_what_each_model_was_sent(
    run: Start, phoenix: PhoenixServer
) -> None:
    run()

    shown = ["input.value" in kept.attributes for kept in model_spans(phoenix)]
    assert (len(shown) > 0, all(shown)) == (True, True)


@pytest.mark.usefixtures("switched_on")
def test_run_command_with_phoenix_on_keeps_what_a_model_was_sent_out_of_the_run_folder(
    run: Start, phoenix: PhoenixServer, tmp_path: Path
) -> None:
    run()

    sent = {
        kept.attributes["llm.input_messages.0.message.content"] for kept in model_spans(phoenix)
    }
    traces = (tmp_path / "run" / "traces.jsonl").read_text("utf-8")
    assert [prompt for prompt in sent if prompt in traces] == []


@pytest.mark.usefixtures("switched_on")
def test_run_command_with_model_text_off_shows_phoenix_none_of_it(
    run: Start, phoenix: PhoenixServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_PHOENIX__MODEL_TEXT", "false")

    run()

    assert [kept for kept in model_spans(phoenix) if "input.value" in kept.attributes] == []


@pytest.mark.usefixtures("switched_on")
def test_run_command_with_phoenix_on_puts_each_event_of_a_call_under_a_block_of_its_agent(
    run: Start, phoenix: PhoenixServer
) -> None:
    run()

    in_calls = [kept for kept in phoenix.spans.values() if "desk.position" in kept.attributes]
    assert {
        phoenix.spans[kept.parent_id or b""].name == kept.attributes["desk.client"]
        for kept in in_calls
        if "desk.call_id" in kept.attributes
    } == {True}


def test_phoenix_command_shows_no_model_text_because_a_run_folder_holds_none(
    run: Start, load: Start, phoenix: PhoenixServer
) -> None:
    run()

    load()

    assert [kept for kept in model_spans(phoenix) if "input.value" in kept.attributes] == []


@pytest.mark.usefixtures("switched_on")
def test_phoenix_command_adds_the_checker_results_to_a_run_already_sent_without_another_span(
    run: Start, load: Start, phoenix: PhoenixServer, tmp_path: Path
) -> None:
    run()
    before = dict(phoenix.spans)

    load("--checker-report", str(checker_report(tmp_path)))

    assert (phoenix.spans, len(phoenix.labels)) == (before, 9)


def test_phoenix_command_says_what_it_loaded(
    run: Start,
    load: Start,
    phoenix: PhoenixServer,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run()
    capsys.readouterr()

    load("--checker-report", str(checker_report(tmp_path)))

    project = project_name("offline", held_history(tmp_path / "run").run_id)
    assert capsys.readouterr().out == (
        f"project: {project}\n"
        f"spans sent: {len(phoenix.spans)}\n"
        "calls: 3 with a span of their own, 0 still open\n"
        "checker results: 3 calls labelled, 0 without a span to label\n"
        f"see: {phoenix.url}/\n"
    )


def test_phoenix_command_fails_when_phoenix_does_not_answer(
    run: Start, load: Start, phoenix: PhoenixServer
) -> None:
    run()
    phoenix.instead = hang_up

    assert load() == cli.EXIT_BAD_CONFIG


def test_phoenix_command_says_how_to_start_phoenix_when_it_does_not_answer(
    run: Start, load: Start, phoenix: PhoenixServer, capsys: pytest.CaptureFixture[str]
) -> None:
    run()
    phoenix.instead = hang_up

    load()

    assert "docker compose up -d --wait phoenix" in capsys.readouterr().err


def test_phoenix_command_refuses_a_folder_without_a_run(
    load: Start, phoenix: PhoenixServer, capsys: pytest.CaptureFixture[str]
) -> None:
    load()

    assert "phoenix error: the run folder holds no run" in capsys.readouterr().err
