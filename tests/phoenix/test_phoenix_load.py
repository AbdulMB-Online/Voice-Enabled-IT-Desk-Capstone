"""Loading a run folder into Phoenix, and how it agrees with what was sent while the run went on.

Phoenix keeps one span for an ID, so both ways must give an event the same ID: also when the same
event happens twice, and when the run was cut short and recovered (docs/adr/phoenix-traces.md).
"""

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from support.broken_service import hang_up, reply
from support.dashboard import call
from support.phoenix import PhoenixServer, phoenix_server, phoenix_settings
from support.resilience import Heard
from support.timing import ManualTimer

from deskagent.adapters.files import TraceFile, create_run, held_history, reopen_run
from deskagent.adapters.memory import MemoryStores
from deskagent.adapters.phoenix.client import open_phoenix
from deskagent.adapters.phoenix.load import Loaded, load_run
from deskagent.adapters.phoenix.mirror import PhoenixMirror
from deskagent.contracts import Agent, CallId, GuardTrace, RunInfo, TraceEvent
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.observability.phoenix_spans import OUTSIDE_CALLS, project_name
from deskagent.ports import Checkpoints, RunFolderError, ServiceUnreachable
from deskagent.resilience.breaker import Breaker

AT = datetime(2026, 3, 2, 9, 30)
INFO = RunInfo(service_url="http://127.0.0.1:8770", mode="offline", stand_ins=())
ONE, TWO = CallId("CALL-1"), CallId("CALL-2")

Work = Callable[[TraceFile, Checkpoints], Awaitable[None]]


def event(call_id: CallId | None = ONE, after: float = 0, took: int | None = None) -> TraceEvent:
    return TraceEvent(
        call_id=call_id,
        client=Agent.TRIAGE,
        at=AT + timedelta(seconds=after),
        duration_ms=took,
        detail=GuardTrace(guard="confirmation", reason="no_yes"),
    )


async def finish(checkpoints: Checkpoints, call_id: CallId) -> None:
    entry = call(call_id).entry
    assert entry is not None
    await checkpoints.begin(call_id)
    await checkpoints.settle(call_id, entry)
    await checkpoints.close(call_id)


async def session(
    folder: Path, server: PhoenixServer, work: Work, *, recover: bool = False, ends: bool = True
) -> None:
    """One start of a run that sends to Phoenix as it goes. Without `ends` it is cut short."""
    persistence = PersistenceReport("memory", held_history(folder) if recover else None)
    kept = (reopen_run if recover else create_run)(folder, INFO)
    kept.write_history(persistence.history(finished=False))
    settings = phoenix_settings(server.url)
    breaker = Breaker("phoenix", settings.breaker, ManualTimer(), Heard())
    async with open_phoenix(settings, breaker) as phoenix:
        project = project_name(INFO.mode, persistence.run_id)
        mirror = PhoenixMirror(phoenix, settings, persistence.run_id, project)
        with TraceFile(MemoryStores().ports().traces, persistence, mirror) as traces:
            traces.start(kept.traces)
            checkpoints = await mirror.following(kept.checkpoints)
            await work(traces, checkpoints)
            if ends:
                held = await kept.checkpoints.all()
                kept.write_submission([each.entry for each in held if each.entry is not None])
                kept.write_history(persistence.history(finished=True))
                if all(each.closed for each in held):
                    mirror.completed()
        await mirror.finish()


async def load(folder: Path, server: PhoenixServer, report: Path | None = None) -> Loaded:
    settings = phoenix_settings(server.url)
    breaker = Breaker("phoenix", settings.breaker, ManualTimer(), Heard())
    async with open_phoenix(settings, breaker) as phoenix:
        return await load_run(phoenix, settings.batch_spans, folder, report)


async def two_calls(traces: TraceFile, checkpoints: Checkpoints) -> None:
    """The same event twice in one call, another call, and something outside any call."""
    await traces.record(event(None))
    await traces.record(event(ONE, after=1, took=200))
    await traces.record(event(ONE, after=1, took=200))
    await traces.record(event(TWO, after=2))
    await finish(checkpoints, ONE)
    await traces.record(event(TWO, after=5, took=100))
    await finish(checkpoints, TWO)


async def cut_short(traces: TraceFile, checkpoints: Checkpoints) -> None:
    """One call is finished. The other is begun, and the run stops there."""
    await traces.record(event(None))
    await traces.record(event(ONE, after=1))
    await finish(checkpoints, ONE)
    await checkpoints.begin(TWO)
    await traces.record(event(TWO, after=2))


async def recovered(traces: TraceFile, checkpoints: Checkpoints) -> None:
    """The call that was cut short goes on half a minute later, with an event it had before."""
    entry = call(TWO).entry
    assert entry is not None
    await traces.record(event(TWO, after=2))
    await traces.record(event(TWO, after=32, took=500))
    await checkpoints.settle(TWO, entry)
    await checkpoints.close(TWO)


def checker_report(folder: Path, *call_ids: str) -> Path:
    path = folder / "report.json"
    per_call = [
        {
            "call_id": call_id,
            "typology": "incident",
            "passed": call_id == ONE,
            "checks": {"outcome": True, "authority": call_id == ONE},
            "facts": {},
            "violations": [] if call_id == ONE else ["third_verification"],
        }
        for call_id in call_ids
    ]
    path.write_text(json.dumps({"passed": False, "per_call": per_call}), "utf-8")
    return path


@pytest.fixture
def live() -> AsyncIterator[PhoenixServer]:
    """The Phoenix that the run sends to while it goes on."""
    with phoenix_server() as running:
        yield running


@pytest.fixture
def fresh() -> AsyncIterator[PhoenixServer]:
    """Another Phoenix, which holds nothing until the folder is loaded into it."""
    with phoenix_server() as running:
        yield running


async def test_load_gives_each_span_the_id_and_content_it_had_when_sent_live(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, two_calls)

    await load(tmp_path, fresh)

    assert fresh.spans == live.spans


async def test_load_gives_the_same_event_at_two_places_two_spans(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, two_calls)

    await load(tmp_path, fresh)

    (first,) = fresh.named(ONE)
    (block,) = fresh.children_of(first)
    assert [kept.attributes["desk.position"] for kept in fresh.children_of(block)] == [1, 2]


async def test_load_after_a_recovery_gives_each_span_the_id_and_content_it_had_when_sent_live(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, cut_short, ends=False)
    await session(tmp_path, live, recovered, recover=True)

    await load(tmp_path, fresh)

    assert fresh.spans == live.spans


async def test_span_of_a_recovered_call_lasts_until_the_call_was_finished(
    tmp_path: Path, live: PhoenixServer
) -> None:
    await session(tmp_path, live, cut_short, ends=False)
    await session(tmp_path, live, recovered, recover=True)

    (second,) = live.named(TWO)
    assert second.end_ns - second.start_ns == 30_500_000_000


async def test_call_that_a_recovery_can_still_finish_has_no_span_of_its_own_yet(
    tmp_path: Path, live: PhoenixServer
) -> None:
    await session(tmp_path, live, cut_short, ends=False)

    assert [live.named(ONE) != [], live.named(TWO)] == [True, []]


async def test_recovered_run_places_its_new_events_after_those_from_before(
    tmp_path: Path, live: PhoenixServer
) -> None:
    await session(tmp_path, live, cut_short, ends=False)
    await session(tmp_path, live, recovered, recover=True)

    (second,) = live.named(TWO)
    (block,) = live.children_of(second)
    assert [kept.attributes["desk.position"] for kept in live.children_of(block)] == [2, 3, 4]


async def test_load_of_a_run_cut_short_leaves_out_the_spans_a_recovery_may_still_change(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, cut_short, ends=False)

    await load(tmp_path, fresh)

    assert [fresh.named(TWO), fresh.named(OUTSIDE_CALLS)] == [[], []]


async def test_load_of_a_run_already_sent_live_adds_no_span(
    tmp_path: Path, live: PhoenixServer
) -> None:
    await session(tmp_path, live, two_calls)
    before = dict(live.spans)

    await load(tmp_path, live, checker_report(tmp_path, ONE, TWO))

    assert live.spans == before


async def test_load_of_a_run_already_sent_live_adds_the_checker_results_to_the_span_of_each_call(
    tmp_path: Path, live: PhoenixServer
) -> None:
    await session(tmp_path, live, two_calls)

    await load(tmp_path, live, checker_report(tmp_path, ONE, TWO))

    (second,) = live.named(TWO)
    assert {name: held["result"]["label"] for name, held in live.labels_of(second).items()} == {
        "checker": "failed",
        "checker outcome": "pass",
        "checker authority": "fail",
        "checker violations": "1",
    }


async def test_load_with_the_checker_results_twice_keeps_one_label_of_each_name(
    tmp_path: Path, live: PhoenixServer
) -> None:
    await session(tmp_path, live, two_calls)
    report = checker_report(tmp_path, ONE, TWO)

    await load(tmp_path, live, report)
    await load(tmp_path, live, report)

    assert len(live.labels) == 8


async def test_load_fills_in_what_phoenix_did_not_take_while_the_run_went_on(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    live.faults.append(reply(503, ""))
    await session(tmp_path, live, two_calls)
    await load(tmp_path, fresh)

    await load(tmp_path, live)

    assert live.spans == fresh.spans


async def test_load_twice_adds_nothing_the_second_time(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, two_calls)
    await load(tmp_path, fresh)
    before = dict(fresh.spans)

    await load(tmp_path, fresh)

    assert fresh.spans == before


async def test_load_puts_the_run_in_a_project_of_its_own(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, two_calls)

    await load(tmp_path, fresh)

    assert fresh.projects() == {project_name("offline", held_history(tmp_path).run_id)}


async def test_load_says_what_it_sent(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, cut_short, ends=False)

    loaded = await load(tmp_path, fresh, checker_report(tmp_path, ONE, TWO))

    assert loaded == Loaded(
        project=project_name("offline", held_history(tmp_path).run_id),
        spans=5,  # three events, and the block and the span of the one call that is closed
        calls=1,
        open_calls=1,
        labelled=1,
        not_labelled=1,
    )


async def test_load_without_the_checker_results_labels_nothing(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, two_calls)

    loaded = await load(tmp_path, fresh)

    assert (loaded.labelled, fresh.labels) == (None, {})


async def test_load_does_not_label_a_call_that_has_no_span_of_its_own(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, cut_short, ends=False)

    await load(tmp_path, fresh, checker_report(tmp_path, ONE, TWO))

    assert {span_id for span_id, _ in fresh.labels} == {fresh.named(ONE)[0].span_id.hex()}


async def test_load_of_a_folder_without_a_run_is_refused(
    tmp_path: Path, fresh: PhoenixServer
) -> None:
    with pytest.raises(RunFolderError, match="no run"):
        await load(tmp_path, fresh)


async def test_load_of_a_run_that_does_not_say_which_run_it_is_is_refused(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, two_calls)
    (tmp_path / "history.json").unlink()

    with pytest.raises(RunFolderError, match="which run"):
        await load(tmp_path, fresh)


async def test_load_with_checker_results_that_cannot_be_read_sends_nothing(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, two_calls)
    (tmp_path / "report.json").write_text("not a report", "utf-8")

    with pytest.raises(RunFolderError, match="checker"):
        await load(tmp_path, fresh, tmp_path / "report.json")

    assert fresh.requests == []


async def test_load_into_a_phoenix_that_does_not_answer_says_so(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    await session(tmp_path, live, two_calls)
    fresh.instead = hang_up

    with pytest.raises(ServiceUnreachable):
        await load(tmp_path, fresh)


async def test_load_at_the_end_of_a_run_takes_the_runs_word_that_it_is_complete(
    tmp_path: Path, live: PhoenixServer, fresh: PhoenixServer
) -> None:
    """The folder says "finished" only after the stores are closed, which is later."""
    await session(tmp_path, live, two_calls)
    held = json.loads((tmp_path / "history.json").read_text("utf-8"))
    (tmp_path / "history.json").write_text(json.dumps({**held, "finished": False}), "utf-8")
    settings = phoenix_settings(fresh.url)
    breaker = Breaker("phoenix", settings.breaker, ManualTimer(), Heard())

    async with open_phoenix(settings, breaker) as phoenix:
        await load_run(phoenix, settings.batch_spans, tmp_path, complete=True)

    assert fresh.spans == live.spans
